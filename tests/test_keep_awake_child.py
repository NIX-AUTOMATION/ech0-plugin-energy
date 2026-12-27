"""«Mantener la computadora despierta» where no app and no call of this process holds it: Linux and a Mac installed
with the line. ECH0 keeps a child process that holds the system awake for as long as the wish is on (Linux:
`systemd-inhibit --what=idle:sleep`; a Mac: `caffeinate -i`), with no privilege, ended when the switch goes off and when
ECH0 stops, however it stops.

`systemd-inhibit` here is a stand-in script with the real one's shape (it starts the command it is given as its own
child and waits for it, and `--list` prints the table the real one prints, with its own row while it lives): nothing of
this proves that a real Linux takes the lock. `caffeinate` is the real one, on a Mac.

On Linux a child that is alive is not believed by that alone: «held» is said only once the lock is seen registered
(`systemd-inhibit --list` names this child; the desktop's own session lists ECH0), and where the desktop's own tool is
(`gnome-session-inhibit`, asked through `gdbus`) it is tried first. `gnome-session-inhibit` and `gdbus` here are
stand-ins too.

The stand-in daemon imports adapters/keep_awake.py from the plugin's folder, and the end-to-end check goes through
the plugin's contract feature.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from backend.adapters import keep_awake

PLUGIN = Path(__file__).resolve().parents[1]
SDK = PLUGIN.parents[1] / "sdk" / "python"
POSIX = pytest.mark.skipif(sys.platform.startswith("win"), reason="a child process holds it only off Windows")

# The stand-in: writes its own pid and its arguments, drops its options, runs the command as a child and waits for it.
# The last line runs only when the command ended by itself, so «ended» is the proof that nothing was left behind.
INHIBIT = """#!/bin/sh
if [ "$1" = "--list" ]; then
  if [ -f "$KA_DIR/list-fails" ]; then echo "Failed to list inhibitors: Access denied" >&2; exit 1; fi
  if [ -f "$KA_DIR/listing" ]; then cat "$KA_DIR/listing"; exit 0; fi
  echo "WHO            UID  USER  PID   COMM            WHAT       WHY                                       MODE"
  echo "NetworkManager 0    root  1042  NetworkManager  sleep      NetworkManager needs to turn off networks delay"
  if [ -f "$KA_DIR/pid" ] && kill -0 "$(cat "$KA_DIR/pid")" 2>/dev/null; then
    echo "ECH0           $(id -u)  $(id -un)  $(cat "$KA_DIR/pid")  systemd-inhibit sleep:idle Keep the computer awake                   block"
  fi
  echo ""
  echo "2 inhibitors listed."
  exit 0
fi
echo "$$" > "$KA_DIR/pid"
printf '%s\\n' "$@" > "$KA_DIR/args"
while [ "${1#--}" != "$1" ]; do shift; done
"$@"
echo ended > "$KA_DIR/ended"
"""
REFUSES = """#!/bin/sh
echo "Failed to inhibit: Access denied" >&2
exit 1
"""
# The desktop's own tool, with the real one's shape: it registers with the session (here: writes its pid where the
# stand-in gdbus looks) unless the test says the session took nothing, runs the command as a child and waits for it.
GNOME = """#!/bin/sh
printf '%s\\n' "$@" > "$KA_DIR/gnome-args"
if [ ! -f "$KA_DIR/gnome-registers-nothing" ]; then echo "$$" > "$KA_DIR/gnome-pid"; fi
while [ "${1#--}" != "$1" ]; do shift; shift; done
"$@"
echo ended > "$KA_DIR/gnome-ended"
"""
# gdbus, for the three calls ECH0 makes: the session's inhibitors, and one inhibitor's application and flags. Another
# program's inhibitor is always there; ECH0's only while the stand-in above lives.
GDBUS = """#!/bin/sh
path=""; method=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --object-path) path="$2"; shift;;
    --method) method="$2"; shift;;
  esac
  shift
done
case "$method" in
  org.gnome.SessionManager.GetInhibitors)
    if [ -f "$KA_DIR/gnome-pid" ] && kill -0 "$(cat "$KA_DIR/gnome-pid")" 2>/dev/null; then
      echo "([objectpath '/org/gnome/SessionManager/Inhibitor3', '/org/gnome/SessionManager/Inhibitor7'],)"
    else
      echo "([objectpath '/org/gnome/SessionManager/Inhibitor3'],)"
    fi;;
  org.gnome.SessionManager.Inhibitor.GetAppId)
    if [ "$path" = "/org/gnome/SessionManager/Inhibitor7" ]; then echo "('ECH0',)"; else echo "('org.mozilla.firefox',)"; fi;;
  org.gnome.SessionManager.Inhibitor.GetFlags)
    if [ -f "$KA_DIR/gnome-flags" ]; then cat "$KA_DIR/gnome-flags"; else echo "(uint32 4,)"; fi;;
  *) echo "Error: no such method" >&2; exit 1;;
esac
"""


def _which(**present):
    return lambda tool: present.get(tool.replace("-", "_"))


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait(check, seconds: float = 8.0) -> bool:
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        if check():
            return True
        time.sleep(0.05)
    return bool(check())


@pytest.fixture
def linux(tmp_path, monkeypatch):
    """A «Linux» whose systemd-inhibit is the stand-in, and the holder ended whatever the test did."""
    tools = tmp_path / "bin"
    tools.mkdir()
    script = tools / "systemd-inhibit"
    script.write_text(INHIBIT, encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("KA_DIR", str(tmp_path))
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(keep_awake, "_release", lambda: "6.8.0-generic")
    yield tmp_path
    keep_awake.release()


# ── the command, per system ─────────────────────────────────────────────────


def test_linux_holds_it_with_systemd_inhibit_and_no_privilege():
    argv = keep_awake.child_argv(platform="linux", which=_which(systemd_inhibit="/usr/bin/systemd-inhibit", cat="/usr/bin/cat"),
                                 release="6.8.0-generic", pid=77)
    assert argv == ["/usr/bin/systemd-inhibit", "--what=idle:sleep", "--who=ECH0", "--why=Keep the computer awake",
                    "--mode=block", "/usr/bin/cat"]
    assert not {"sudo", "pkexec", "doas"} & set(argv)


def test_linux_without_systemd_inhibit_has_no_command():
    assert keep_awake.child_argv(platform="linux", which=_which(cat="/usr/bin/cat"), release="6.8.0", pid=77) is None
    assert keep_awake.child_argv(platform="linux", which=_which(systemd_inhibit="/usr/bin/systemd-inhibit"), release="6.8.0", pid=77) is None


def test_linux_inside_windows_has_no_command():
    """Through WSL the lock would be Linux's own: the computer is Windows', and it would sleep all the same."""
    found = _which(systemd_inhibit="/usr/bin/systemd-inhibit", cat="/usr/bin/cat")
    assert keep_awake.child_argv(platform="linux", which=found, release="5.15.167.4-microsoft-standard-WSL2", pid=77) is None


def test_a_mac_holds_it_with_caffeinate_for_as_long_as_ech0_lives():
    argv = keep_awake.child_argv(platform="darwin", which=_which(caffeinate="/usr/bin/caffeinate"), release="25.5.0", pid=77)
    assert argv == ["/usr/bin/caffeinate", "-i", "-w", "77"]
    assert keep_awake.child_argv(platform="darwin", which=_which(), release="25.5.0", pid=77) is None


def test_windows_and_other_systems_have_no_command():
    found = _which(systemd_inhibit="/usr/bin/systemd-inhibit", cat="/bin/cat", caffeinate="/usr/bin/caffeinate")
    assert keep_awake.child_argv(platform="win32", which=found, release="10", pid=77) is None
    assert keep_awake.child_argv(platform="freebsd14", which=found, release="14.0", pid=77) is None


# ── who holds it, per system and edition ────────────────────────────────────


def test_who_holds_the_computer_awake(monkeypatch):
    there = lambda **kw: ["x"]  # noqa: E731
    monkeypatch.setattr(keep_awake, "child_argv", there)
    monkeypatch.setattr(sys, "platform", "darwin")
    assert keep_awake.holder("app") == "app"
    assert keep_awake.holder("installed") == "child"
    monkeypatch.setattr(sys, "platform", "linux")
    assert keep_awake.holder("installed") == "child"
    assert keep_awake.holder("app") == "child"  # a checkout run on Linux
    assert keep_awake.holder("docker") is None  # the computer is the host's, not the container's
    monkeypatch.setattr(sys, "platform", "win32")
    assert keep_awake.holder("installed") == "self"
    monkeypatch.setattr(keep_awake, "child_argv", lambda **kw: None)
    monkeypatch.setattr(sys, "platform", "linux")
    assert keep_awake.holder("installed") is None
    monkeypatch.setattr(sys, "platform", "darwin")
    assert keep_awake.holder("installed") is None
    assert keep_awake.holder("app") == "app"


def test_with_no_edition_told_nothing_is_started(monkeypatch):
    """Until setup says which edition this is (set_edition, at start), no child is ever started: a test or a tool
    that saves the wish does not leave a process holding the computer awake."""
    monkeypatch.setattr(keep_awake, "child_argv", lambda **kw: ["x"])
    monkeypatch.setattr(keep_awake, "_edition", lambda: None)
    started = []
    monkeypatch.setattr(keep_awake.subprocess, "Popen", lambda *a, **kw: started.append(a))
    monkeypatch.setattr(sys, "platform", "linux")
    assert keep_awake.holder() is None
    assert keep_awake.aplicar(True) is False
    monkeypatch.setattr(sys, "platform", "darwin")
    assert keep_awake.holder() == "app"
    assert keep_awake.aplicar(True) is False
    assert started == []


def test_the_edition_setup_tells_is_the_one_used(monkeypatch):
    monkeypatch.setattr(keep_awake, "child_argv", lambda **kw: ["x"])
    monkeypatch.setattr(keep_awake, "_edition", lambda: None)
    monkeypatch.setattr(sys, "platform", "darwin")
    keep_awake.set_edition(lambda: "installed")
    assert keep_awake.holder() == "child"
    assert keep_awake.holder("app") == "app"  # a caller that names the edition is believed


# ── the child: started, held, ended ─────────────────────────────────────────


@POSIX
def test_on_starts_the_child_and_off_ends_it(linux):
    assert keep_awake.held() is False
    assert keep_awake.aplicar(True, "installed") is True
    assert keep_awake.held(wait=keep_awake.GRACE) is True
    assert _wait(lambda: (linux / "args").exists() and (linux / "pid").exists())
    assert (linux / "args").read_text().split("\n")[:5] == ["--what=idle:sleep", "--who=ECH0", "--why=Keep the computer awake",
                                                            "--mode=block", shutil.which("cat")]
    pid = int((linux / "pid").read_text())
    assert _alive(pid)

    assert keep_awake.aplicar(False, "installed") is True
    assert keep_awake.held() is False
    assert _wait(lambda: not _alive(pid))
    # The command ended by itself (its input closed), so the stand-in went on to its last line: nothing left behind.
    assert _wait(lambda: (linux / "ended").exists())


@POSIX
def test_on_twice_keeps_one_child(linux):
    keep_awake.aplicar(True, "installed")
    assert keep_awake.held(wait=keep_awake.GRACE) is True
    assert _wait(lambda: (linux / "pid").exists())
    first = int((linux / "pid").read_text())
    keep_awake.aplicar(True, "installed")
    time.sleep(0.3)
    assert int((linux / "pid").read_text()) == first and _alive(first)


@POSIX
def test_a_system_that_refuses_is_not_held(linux):
    """systemd-inhibit ends at once when the system says no (no logind, or its rules refuse): that is not «awake»."""
    (linux / "bin" / "systemd-inhibit").write_text(REFUSES, encoding="utf-8")
    assert keep_awake.aplicar(True, "installed") is True
    assert keep_awake.held(wait=5.0) is False
    assert keep_awake.held() is False


@POSIX
def test_a_child_that_died_is_started_again_by_the_next_on(linux):
    keep_awake.aplicar(True, "installed")
    assert _wait(lambda: (linux / "pid").exists())
    first = int((linux / "pid").read_text())
    os.kill(first, signal.SIGKILL)
    # Until the system has ended it, the child still looks alive and the next «on» rightly keeps it: wait for its end,
    # not only for held() to say no (it says no at once while the start is not settled yet).
    assert _wait(lambda: keep_awake._child is None or keep_awake._child.poll() is not None)
    assert keep_awake.held() is False
    (linux / "pid").unlink()
    keep_awake.aplicar(True, "installed")
    assert keep_awake.held(wait=keep_awake.GRACE) is True
    assert _wait(lambda: (linux / "pid").exists())
    assert int((linux / "pid").read_text()) != first


# ── never left behind: ECH0 stops, however it stops ─────────────────────────

# A stand-in for ECH0: turns the wish on as the daemon does, says so, and waits to be stopped.
DAEMON = textwrap.dedent("""
    import sys, time
    sys.platform = {platform!r}
    from backend.adapters import keep_awake
    keep_awake._release = lambda: "6.8.0-generic"
    keep_awake.set_edition(lambda: "installed")
    assert keep_awake.aplicar(True) is True
    assert keep_awake.held(wait=keep_awake.GRACE) is True
    print(keep_awake._child.pid, flush=True)
    {then}
""")


def _daemon(platform: str, then: str, env: dict) -> tuple[subprocess.Popen, int]:
    code = DAEMON.format(platform=platform, then=then)
    env = {**os.environ, **env, "PYTHONPATH": os.pathsep.join([str(PLUGIN), str(SDK)])}
    process = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    line = process.stdout.readline().strip()
    assert line.isdigit(), process.stderr.read()
    return process, int(line)


@POSIX
@pytest.mark.parametrize("stop", ["kill", "term", "exit"])
def test_linux_the_child_ends_when_ech0_stops_however_it_stops(linux, stop):
    """Killed outright (no handler runs), ended by the system, or leaving by itself: the child's input closes with
    ECH0, the command ends, and systemd-inhibit lets go of the lock."""
    env = {"KA_DIR": str(linux), "PATH": os.environ["PATH"]}
    process, child = _daemon("linux", "time.sleep(0.2)" if stop == "exit" else "time.sleep(60)", env)
    try:
        assert _alive(child)
        if stop == "kill":
            process.send_signal(signal.SIGKILL)
        elif stop == "term":
            process.send_signal(signal.SIGTERM)
        process.wait(timeout=10)
        assert _wait(lambda: not _alive(child)), "the child was left behind"
        assert _wait(lambda: (linux / "ended").exists())
    finally:
        if process.poll() is None:
            process.kill()
        if _alive(child):
            os.kill(child, signal.SIGKILL)


def _asserted_by(pid: int) -> bool:
    """Whether the system lists `pid` as holding it awake (`pmset -g assertions`, read only)."""
    listed = subprocess.run(["/usr/bin/pmset", "-g", "assertions"], capture_output=True, text=True, timeout=10).stdout
    return any(f"pid {pid}(caffeinate)" in line and "PreventUserIdleSystemSleep" in line for line in listed.splitlines())


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("caffeinate"), reason="the real caffeinate, on a Mac")
@pytest.mark.parametrize("stop", ["kill", "exit"])
def test_a_mac_the_real_caffeinate_holds_it_and_ends_when_ech0_stops(stop):
    process, child = _daemon("darwin", "time.sleep(1.5)" if stop == "exit" else "time.sleep(60)", {})
    try:
        assert _alive(child)
        assert _wait(lambda: _asserted_by(child), 5.0), "the system does not list caffeinate's hold"
        if stop == "kill":
            process.send_signal(signal.SIGKILL)
        process.wait(timeout=10)
        assert _wait(lambda: not _alive(child)), "caffeinate was left behind"
        assert not _asserted_by(child)
    finally:
        if process.poll() is None:
            process.kill()
        if _alive(child):
            os.kill(child, signal.SIGKILL)


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("caffeinate"), reason="the real caffeinate, on a Mac")
def test_a_mac_off_ends_the_real_caffeinate():
    try:
        assert keep_awake.aplicar(True, "installed") is True
        assert keep_awake.held(wait=0.5) is True
        child = keep_awake._child.pid
        assert _wait(lambda: _asserted_by(child), 5.0)
        keep_awake.aplicar(False, "installed")
        assert keep_awake.held() is False
        assert _wait(lambda: not _alive(child))
        assert not _asserted_by(child)
    finally:
        keep_awake.release()


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("caffeinate"), reason="the real caffeinate, on a Mac")
def test_a_mac_installed_with_the_line_through_the_contract_end_to_end(tmp_path):
    """nix.energy's own operations over the real caffeinate: the switch on is answered once the system lists the hold,
    the wish is kept, `held` follows the child, and off ends it."""
    from backend.features.keep_awake.handler import KeepAwake

    said = []
    journal = type("J", (), {"append": lambda _self, who, line, project=None: said.append(line)})()
    energy = KeepAwake(keep_awake, tmp_path / "energia.json", lambda: "installed", journal, lambda url: None)
    try:
        assert energy.get() == {"awake": False, "helper": None, "mac": True, "own": True, "can": True, "held": False}
        assert energy.set(on=True) == {"awake": True, "helper": None}
        child = keep_awake._child.pid
        assert _wait(lambda: _asserted_by(child), 5.0)
        assert energy.get() == {"awake": True, "helper": None, "mac": True, "own": True, "can": True, "held": True}
        assert (tmp_path / "energia.json").read_text() == '{"awake": true}\n'
        assert energy.set(on=False) == {"awake": False, "helper": None}
        assert _wait(lambda: not _alive(child)) and not _asserted_by(child)
        assert energy.get() == {"awake": False, "helper": None, "mac": True, "own": True, "can": True, "held": False}
        assert said == ["mantener la computadora despierta: sí", "mantener la computadora despierta: no"]
    finally:
        keep_awake.release()


# ── «held» is what the system lists, never only a child that is alive ────────

TABLE = """WHO            UID  USER   PID   COMM            WHAT       WHY                                       MODE
ModemManager   0    root   1090  ModemManager    sleep      ModemManager needs to reset devices       delay
NetworkManager 0    root   1042  NetworkManager  sleep      NetworkManager needs to turn off networks delay
ECH0           1000 hector 4242  systemd-inhibit sleep:idle Keep the computer awake                   block

3 inhibitors listed.
"""
# What systemd printed before its table (239, as on the long-lived server distributions).
BLOCKS = """     Who: NetworkManager (UID 0/root, PID 1042/NetworkManager)
    What: sleep
     Why: NetworkManager needs to turn off networks
    Mode: delay

     Who: ECH0 (UID 1000/hector, PID 4242/systemd-inhibit)
    What: sleep:idle
     Why: Keep the computer awake
    Mode: block

2 inhibitors listed.
"""


@pytest.mark.parametrize("listing", [TABLE, BLOCKS])
def test_the_lock_is_read_from_systemd_inhibits_own_list(listing):
    assert keep_awake.logind_lists(listing, pid=4242, uid=1000) is True
    assert keep_awake.logind_lists(listing, pid=4243, uid=1000) is False  # another process' lock, even one named ECH0
    assert keep_awake.logind_lists(listing, pid=4242, uid=1001) is False  # another account's
    assert keep_awake.logind_lists(listing, pid=1042, uid=0) is False  # not ECH0's row


@pytest.mark.parametrize("change", [("block", "delay"), ("sleep:idle", "idle"), ("sleep:idle", "shutdown"),
                                    ("ECH0 ", "ECHO "), ("4242", "42420"), ("sleep:idle", "sleep:idle:shutdown")])
@pytest.mark.parametrize("listing", [TABLE, BLOCKS])
def test_a_row_that_is_not_exactly_the_lock_asked_for_is_not_the_lock(listing, change):
    """Read strictly: the mode that only delays, a lock that does not cover sleep, another name, another process."""
    assert keep_awake.logind_lists(listing.replace(*change), pid=4242, uid=1000) is False


@pytest.mark.parametrize("listing", ["", "No inhibitors.\n", "0 inhibitors listed.\n", "Failed to list inhibitors: Access denied\n",
                                     "ECH0 1000 hector 4242\n", "\x00\xff garbage 4242 block sleep:idle ECH0 1000\n",
                                     TABLE.split("\n")[0] + "\n"])
def test_a_list_that_names_no_such_lock_is_a_no(listing):
    assert keep_awake.logind_lists(listing, pid=4242, uid=1000) is False


def test_the_sessions_answers_are_read_strictly():
    paths = keep_awake.gnome_inhibitors("([objectpath '/org/gnome/SessionManager/Inhibitor3', '/org/gnome/SessionManager/Inhibitor7'],)\n")
    assert paths == ["/org/gnome/SessionManager/Inhibitor3", "/org/gnome/SessionManager/Inhibitor7"]
    assert keep_awake.gnome_inhibitors("([objectpath '/org/gnome/SessionManager/Inhibitor3'],)\n") == ["/org/gnome/SessionManager/Inhibitor3"]
    for nothing in ("(@ao [],)\n", "", "Error: GDBus.Error: no such name\n", "([objectpath '/org/evil/x --dest y'],)\n",
                    "([objectpath '/org/gnome/SessionManager/Inhibitor3', 'rm -rf'],)\n"):
        assert keep_awake.gnome_inhibitors(nothing) == []
    assert keep_awake.gnome_text("('ECH0',)\n") == "ECH0"
    assert keep_awake.gnome_text("('ECH0', 'x')\n") is None and keep_awake.gnome_text("ECH0\n") is None
    assert keep_awake.gnome_number("(uint32 4,)\n") == 4 and keep_awake.gnome_number("(uint32 12,)\n") == 12
    assert keep_awake.gnome_number("(4,)\n") is None and keep_awake.gnome_number("(uint32 four,)\n") is None


def test_linux_tries_the_desktops_own_tool_first_where_it_can_be_asked():
    """`gnome-session-inhibit` is what a GNOME desktop honours before it suspends by itself; it is used only where
    `gdbus` is too, since that is how ECH0 sees whether the session took it. It asks against suspend only: the screen
    still turns off and locks. Without it, logind's lock as before."""
    logind = ["/usr/bin/systemd-inhibit", "--what=idle:sleep", "--who=ECH0", "--why=Keep the computer awake", "--mode=block", "/usr/bin/cat"]
    session = ["/usr/bin/gnome-session-inhibit", "--inhibit", "suspend", "--app-id", "ECH0", "--reason", "Keep the computer awake", "/usr/bin/cat"]
    everything = _which(systemd_inhibit="/usr/bin/systemd-inhibit", cat="/usr/bin/cat", gdbus="/usr/bin/gdbus",
                        gnome_session_inhibit="/usr/bin/gnome-session-inhibit")
    assert keep_awake.child_ways(platform="linux", which=everything, release="6.8.0", pid=77) == [("session", session), ("logind", logind)]
    assert keep_awake.child_argv(platform="linux", which=everything, release="6.8.0", pid=77) == session
    no_gdbus = _which(systemd_inhibit="/usr/bin/systemd-inhibit", cat="/usr/bin/cat", gnome_session_inhibit="/usr/bin/gnome-session-inhibit")
    assert keep_awake.child_ways(platform="linux", which=no_gdbus, release="6.8.0", pid=77) == [("logind", logind)]
    only_session = _which(cat="/usr/bin/cat", gdbus="/usr/bin/gdbus", gnome_session_inhibit="/usr/bin/gnome-session-inhibit")
    assert keep_awake.child_ways(platform="linux", which=only_session, release="6.8.0", pid=77) == [("session", session)]
    assert keep_awake.child_ways(platform="linux", which=everything, release="5.15.167.4-microsoft-standard-WSL2", pid=77) == []
    assert keep_awake.child_ways(platform="darwin", which=_which(caffeinate="/usr/bin/caffeinate"), release="25.5.0", pid=77) == [
        ("caffeinate", ["/usr/bin/caffeinate", "-i", "-w", "77"])]
    for argv in (session, logind):
        assert not {"sudo", "pkexec", "doas"} & set(argv)


def _put(folder: Path, name: str, script: str) -> None:
    tool = folder / "bin" / name
    tool.write_text(script, encoding="utf-8")
    tool.chmod(0o755)


@POSIX
def test_linux_a_child_that_lives_but_is_not_listed_is_not_held(linux):
    """The skeptic's case: the command runs, and the system's list does not name its lock. Alive is not «awake»: the
    answer is no, and the child is not left running for nothing."""
    (linux / "listing").write_text(TABLE.replace("4242", "1"), encoding="utf-8")
    assert keep_awake.aplicar(True, "installed") is True
    assert _wait(lambda: (linux / "pid").exists())
    pid = int((linux / "pid").read_text())
    assert keep_awake.held(wait=keep_awake.GRACE) is False
    assert keep_awake.held() is False
    assert _wait(lambda: not _alive(pid)), "a child that holds nothing was left behind"


@POSIX
def test_linux_a_list_that_cannot_be_read_is_not_held(linux):
    (linux / "list-fails").write_text("", encoding="utf-8")
    assert keep_awake.aplicar(True, "installed") is True
    assert keep_awake.held(wait=keep_awake.GRACE) is False
    assert keep_awake.held() is False


@POSIX
def test_linux_held_is_not_said_before_the_list_was_read(linux, monkeypatch):
    """Right after the start, with no time given, nothing has confirmed the lock yet: the answer is no, not a guess."""
    monkeypatch.setattr(keep_awake, "_logind_holds", lambda child: (time.sleep(0.4), True)[1])
    assert keep_awake.aplicar(True, "installed") is True
    assert keep_awake.held() is False
    assert keep_awake.held(wait=keep_awake.GRACE) is True
    assert keep_awake.held() is True


@POSIX
def test_linux_the_desktops_own_tool_holds_it_once_the_session_lists_it(linux):
    _put(linux, "gnome-session-inhibit", GNOME)
    _put(linux, "gdbus", GDBUS)
    assert keep_awake.aplicar(True, "installed") is True
    assert keep_awake.held(wait=keep_awake.GRACE) is True
    assert (linux / "gnome-args").read_text().split("\n")[:7] == ["--inhibit", "suspend", "--app-id", "ECH0", "--reason",
                                                                  "Keep the computer awake", shutil.which("cat")]
    pid = int((linux / "gnome-pid").read_text())
    assert _alive(pid) and keep_awake._child.pid == pid
    assert not (linux / "pid").exists()  # logind's lock was not asked for as well
    assert keep_awake.aplicar(False, "installed") is True
    assert keep_awake.held() is False
    assert _wait(lambda: not _alive(pid)) and _wait(lambda: (linux / "gnome-ended").exists())


@POSIX
@pytest.mark.parametrize("why", ["registers-nothing", "other-flags"])
def test_linux_a_session_that_did_not_take_it_falls_back_to_logind(linux, why):
    """The desktop's tool ran and the session does not list ECH0 against suspend: it is ended, and logind's lock is
    asked for and checked in its turn."""
    _put(linux, "gnome-session-inhibit", GNOME)
    _put(linux, "gdbus", GDBUS)
    if why == "registers-nothing":
        (linux / "gnome-registers-nothing").write_text("", encoding="utf-8")
    else:
        (linux / "gnome-flags").write_text("(uint32 8,)\n", encoding="utf-8")
    assert keep_awake.aplicar(True, "installed") is True
    assert keep_awake.held(wait=keep_awake.GRACE) is True
    assert _wait(lambda: (linux / "gnome-ended").exists()), "the desktop's tool was left running"
    assert keep_awake._child.pid == int((linux / "pid").read_text())


@POSIX
def test_linux_with_no_way_that_registers_nothing_is_left_running(linux):
    _put(linux, "gnome-session-inhibit", GNOME)
    _put(linux, "gdbus", GDBUS)
    (linux / "gnome-registers-nothing").write_text("", encoding="utf-8")
    (linux / "list-fails").write_text("", encoding="utf-8")
    assert keep_awake.aplicar(True, "installed") is True
    assert keep_awake.held(wait=keep_awake.GRACE) is False
    assert keep_awake._child is None
    assert _wait(lambda: (linux / "gnome-ended").exists()) and _wait(lambda: (linux / "ended").exists())


def test_the_switch_waits_long_enough_for_every_way_to_be_tried():
    assert keep_awake.GRACE >= 2 * keep_awake.CONFIRM_S and keep_awake.GRACE <= 6.0


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("caffeinate"), reason="the real caffeinate, on a Mac")
def test_a_mac_is_not_made_to_wait_linuxs_time():
    """Linux's wait covers every way being tried; a Mac's caffeinate is believed after a second, as before."""
    try:
        assert keep_awake.aplicar(True, "installed") is True
        began = time.monotonic()
        assert keep_awake.held(wait=keep_awake.GRACE) is True
        assert time.monotonic() - began < keep_awake.MAC_GRACE + 0.5
    finally:
        keep_awake.release()
