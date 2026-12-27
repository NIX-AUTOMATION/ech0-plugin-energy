"""Keeping the computer awake, even with the lid closed (moved from the core's capabilities/mac/keep_awake.py, ECH0 0.35).

The plugin only keeps what the person wants (`energia.json`). Who does it depends on the computer:

- The Mac app: it polls this plugin every few seconds (GET /energia/app), holds macOS's assertion against sleep and
  asks its privileged helper (ECH0Helper) for `pmset disablesleep`, the only thing that keeps a MacBook awake with the
  lid closed. On every poll the app says how the helper is (`reportar`), and the screen shows it.
- Windows: no native app holds anything, so this process does: `SetThreadExecutionState(ES_CONTINUOUS |
  ES_SYSTEM_REQUIRED)` from one thread that lives (the request belongs to the thread that made it and is released
  when that thread ends; ES_CONTINUOUS is a state, not a pulse). `_bucle` is that thread, fed through a queue.
  `ES_DISPLAY_REQUIRED` on purpose not: the person asked that the computer not sleep, not that the screen stay on.
- Linux, and a Mac installed with the line (no app, so no window to hold anything): a child process of this one holds
  the system awake for as long as it lives, with no privilege. On Linux, `systemd-inhibit --what=idle:sleep` running
  `cat` on a pipe this process keeps open; on a Mac, `caffeinate -i -w <this process>`. The child ends when the switch
  goes off, when the plugin stops (`shutdown`), and however this process ends: the pipe closes with it and `cat` ends,
  and `caffeinate -w` leaves when the process it watches does. Nothing is written that outlives ECH0. Where there is no
  such command (no systemd-inhibit, Linux inside Windows, a container) nothing here can do it, and `holder()` says None.

On Linux a child that is alive is not taken for a computer held awake. After it starts, the lock is looked for where
the system lists it, and `held()` says yes only once it is there: `systemd-inhibit --list` must name this very child
(its process, this account, the lock asked for, the mode that blocks), read strictly (`logind_lists`). Where the
desktop's own tool is (`gnome-session-inhibit`, with `gdbus` to ask the session what it holds) it is tried first,
against suspend only, because that is what a GNOME desktop looks at before it suspends by itself; logind's lock comes
after it. A way whose lock is not seen within CONFIRM_S is ended and the next one tried (`_settle`, a thread, so the
start does not wait); with none left there is no child and the answer is no. None of this was run on a real Linux.

The children never inherit this plugin's secrets (`_child_env`).
"""

from __future__ import annotations

import atexit
import contextlib
import json
import os
import platform as platform_info
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

# What the app can report about the helper.
ESTADOS = {"ok", "falta_aprobar", "no_registrado", "error"}
# No word from the app in this time means no app (a checkout, or it hung).
SIN_APP = 30.0
# Where the panel sends the user when this needs something from the system. On macOS, System Settings › General ›
# Login Items, where the privileged helper is approved. On Windows there is no helper to approve (this process holds
# it, see below), so the useful place is Settings › System › Power & sleep, where the user decides what the laptop
# does when the lid closes. Opening ECH0 at sign-in is NOT done from here on either: on macOS the native app
# registers it (SMAppService, VoiceApp.swift) and on Windows it is the installer's. TODO(windows): the installer
# creates the startup entry (a shortcut in the Startup folder or a Run value) and shows it in
# accesos' Windows list (`system.startup`); this process never touches the registry.
AJUSTES = (
    "ms-settings:powersleep"
    if sys.platform.startswith("win")
    else "x-apple.systempreferences:com.apple.LoginItems-Settings.extension"
)

_ayudante = {"estado": None, "at": 0.0}


def read_setting(path: Path) -> bool:
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("awake") is True


def save_setting(path: Path, awake: bool, edition: str | None = None) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}.{secrets.token_hex(4)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps({"awake": bool(awake)}) + "\n")
    os.replace(tmp, path)
    # Saving is also doing it, where nobody else does.
    if edition is None:
        aplicar(awake)
    else:
        aplicar(awake, edition)


# ── holding it, where no native app holds it ────────────────────────────────

# SetThreadExecutionState's flags, as winbase.h defines them.
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

# What reaches the thread: True (stay awake), False (you may sleep), None (the end).
_cola: "queue.Queue[bool | None]" = queue.Queue()
_hilo: threading.Thread | None = None
_arranque = threading.Lock()


def _api():
    """`kernel32`, or None where this does not apply. The tests replace it.

    The function's types are declared: ES_CONTINUOUS is 0x80000000, which does not fit the signed `int` ctypes
    converts to by default. With `c_uint32` the number goes as it is, whatever the truncation would do.
    """
    if not sys.platform.startswith("win"):
        return None
    import ctypes

    k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    k32.SetThreadExecutionState.argtypes = [ctypes.c_uint32]
    k32.SetThreadExecutionState.restype = ctypes.c_uint32
    return k32


def _bucle(api, cola) -> None:
    """The thread that holds the request. It lives until it receives None.

    It has to be this thread and no other: the request belongs to the thread that makes it and is released when that
    thread ends. And it is only called when what the person wants changes, because ES_CONTINUOUS is a state, not a
    heartbeat.
    """
    puesto = False
    while True:
        quiere = cola.get()
        if quiere is None:
            if puesto:
                api.SetThreadExecutionState(ES_CONTINUOUS)
            return
        if bool(quiere) == puesto:
            continue
        puesto = bool(quiere)
        api.SetThreadExecutionState(
            ES_CONTINUOUS | ES_SYSTEM_REQUIRED if puesto else ES_CONTINUOUS
        )


def aplicar(awake: bool, edition: str | None = None) -> bool:
    """That the system does not sleep, or that it may again. True when this computer is one where it is done in here.

    On macOS with the app it returns False and does nothing: the native app holds it, and it can also ask its helper for
    `pmset disablesleep`, the only thing that lasts with the lid closed. Doing it here too would add nothing.

    Where a child process holds it (`holder()` says "child": Linux, a Mac installed with the line) it starts the child
    or ends it, without waiting for the system's answer: `held()` tells whether it is holding.
    """
    global _hilo
    api = _api()
    if api is None:
        if holder(edition) != "child":
            return False
        if awake:
            _start_child()
        else:
            release()
        return True
    with _arranque:
        if _hilo is None or not _hilo.is_alive():
            _hilo = threading.Thread(
                target=_bucle, args=(api, _cola), name="energia", daemon=True
            )
            _hilo.start()
    _cola.put(bool(awake))
    return True


# ── holding it with a child process: Linux, and a Mac without the app ───────

# How long keep_awake.set waits for the answer after it starts the child: on Linux, the time for every way to be tried
# and its lock looked for. A Mac's caffeinate has no «no» to give: it is believed once it is MAC_GRACE old, as before.
GRACE = 4.0
MAC_GRACE = 1.0
# Linux: how long one way is given to show its lock in the system's list before it is ended and the next one tried,
# the pause between looks, and how long one look may take.
CONFIRM_S = 1.5
CONFIRM_PAUSE_S = 0.05
LOOK_TIMEOUT_S = 2.0
# What each way registers under, and what is looked for in the lists.
WHO = "ECH0"
WHY = "Keep the computer awake"
LOGIND_WHAT = frozenset({"idle", "sleep"})
# The GNOME session's flag for «do not suspend» (gnome-session's GsmInhibitorFlag), and its names on the bus.
GNOME_SUSPEND = 4
GNOME_BUS = "org.gnome.SessionManager"
GNOME_PATH = "/org/gnome/SessionManager"
# How many of the session's inhibitors are asked about, newest first.
GNOME_LOOKS = 16

# Which edition this ECH0 is ("app", "installed" or "docker": ech0_plugin.platform.paths edition()). This module reads
# nothing else, so the plugin's setup tells it at start (set_edition). Until then it is None, and no child is ever
# started.
_edition: Callable[[], str | None] = lambda: None  # noqa: E731

_child: subprocess.Popen | None = None
_child_since = 0.0
_child_lock = threading.RLock()
_at_exit = False
# Linux: which way the child is ("session", "logind"; "caffeinate" on a Mac), the ways not tried yet, whether the
# system's list showed this child's lock, and the mark of the start being settled (set once there is an answer).
_way: str | None = None
_ways_left: list[tuple[str, list[str]]] = []
_confirmed = False
_settled: threading.Event | None = None


def set_edition(read_setting: Callable[[], str | None]) -> None:
    global _edition
    _edition = read_setting


def _release() -> str:
    """The kernel's release, where Linux inside Windows names Microsoft. The tests replace it."""
    return platform_info.release()


def child_ways(platform: str | None = None, which: Callable[[str], str | None] = shutil.which,
               release: str | None = None, pid: int | None = None) -> list[tuple[str, list[str]]]:
    """Every command that can hold this computer awake for as long as it lives, the one to try first at the head; empty
    where there is none. Each is (its name, its command).

    Linux, "session": `gnome-session-inhibit --inhibit suspend`, the desktop's own tool, which keeps the session's
    inhibitor while its command runs. It is what a GNOME desktop looks at before it suspends by itself. Against
    suspend only: the screen still turns off and locks. Only where `gdbus` is too, which is how ECH0 sees whether the
    session took it (`_session_holds`); where there is no GNOME session the tool registers nothing and the next way is
    tried.
    Linux, "logind": `systemd-inhibit` takes logind's lock against idle and sleep and keeps it while its command runs.
    In both the command is `cat`, which ends when its input (a pipe this process keeps open) closes. Not inside Windows
    (WSL): the lock would be Linux's own and the computer would sleep all the same.
    A Mac, "caffeinate": `caffeinate -i` (no idle sleep), leaving by itself when process `pid` (this one) is gone (`-w`).
    None needs a privilege, and none is ever run through sudo.
    """
    platform = sys.platform if platform is None else platform
    if platform == "darwin":
        caffeinate = which("caffeinate")
        return [("caffeinate", [caffeinate, "-i", "-w", str(os.getpid() if pid is None else pid)])] if caffeinate else []
    if platform.startswith("linux"):
        if "microsoft" in (_release() if release is None else release).lower():
            return []
        cat = which("cat")
        if not cat:
            return []
        ways = []
        session, gdbus, inhibit = which("gnome-session-inhibit"), which("gdbus"), which("systemd-inhibit")
        if session and gdbus:
            ways.append(("session", [session, "--inhibit", "suspend", "--app-id", WHO, "--reason", WHY, cat]))
        if inhibit:
            ways.append(("logind", [inhibit, "--what=idle:sleep", f"--who={WHO}", f"--why={WHY}", "--mode=block", cat]))
        return ways
    return []


def child_argv(platform: str | None = None, which: Callable[[str], str | None] = shutil.which,
               release: str | None = None, pid: int | None = None) -> list[str] | None:
    """The command tried first to hold this computer awake (`child_ways`), or None where there is none."""
    ways = child_ways(platform=platform, which=which, release=release, pid=pid)
    return ways[0][1] if ways else None


# ── Linux: whether the system lists the lock ────────────────────────────────

_OLD_WHO = re.compile(r"Who: (\S+) \(UID (\d+)/\S+, PID (\d+)/\S+\)")
_GNOME_LIST = re.compile(r"\(\[objectpath ((?:'[^']*')(?:, '[^']*')*)\],\)")
_GNOME_INHIBITOR = re.compile(GNOME_PATH + r"/Inhibitor\d+")


def logind_lists(listing: str, pid: int, uid: int) -> bool:
    """Whether `listing` (what `systemd-inhibit --list` printed) names the lock ECH0 asked for: held by process `pid`
    of account `uid`, under ECH0's name, against exactly idle and sleep, in the mode that blocks. Read strictly, in
    both shapes systemd prints: the table (one line per lock: WHO UID USER PID COMM WHAT WHY MODE) and, before it,
    one block of «Who / What / Why / Mode» lines per lock. Anything else is a no."""
    lines = listing.splitlines()
    for line in lines:
        cells = line.split()
        if (len(cells) >= 8 and cells[0] == WHO and cells[1] == str(uid) and cells[3] == str(pid)
                and frozenset(cells[5].split(":")) == LOGIND_WHAT and cells[-1] == "block"):
            return True
    for at, line in enumerate(lines):
        who = _OLD_WHO.fullmatch(line.strip())
        if who is None or who.group(1) != WHO or who.group(2) != str(uid) or who.group(3) != str(pid):
            continue
        rest = [each.strip() for each in lines[at + 1:at + 4]]
        if (len(rest) == 3 and rest[0].startswith("What: ") and frozenset(rest[0][6:].split(":")) == LOGIND_WHAT
                and rest[1].startswith("Why: ") and rest[2] == "Mode: block"):
            return True
    return False


def gnome_inhibitors(answer: str) -> list[str]:
    """The inhibitors' paths in gdbus' answer to the session's GetInhibitors; empty for anything that is not exactly
    that answer with exactly such paths."""
    found = _GNOME_LIST.fullmatch(answer.strip())
    if found is None:
        return []
    paths = [each[1:-1] for each in found.group(1).split(", ")]
    return paths if all(_GNOME_INHIBITOR.fullmatch(path) for path in paths) else []


def gnome_text(answer: str) -> str | None:
    """The one text in gdbus' answer («('ECH0',)»), or None."""
    found = re.fullmatch(r"\('([^']*)',\)", answer.strip())
    return found.group(1) if found else None


def gnome_number(answer: str) -> int | None:
    """The one number in gdbus' answer («(uint32 4,)»), or None."""
    found = re.fullmatch(r"\(uint32 (\d+),\)", answer.strip())
    return int(found.group(1)) if found else None


def _look(argv: list[str]) -> str | None:
    """What a command that only lists printed, or None when it failed, took too long or printed no text. Its words
    are asked for in plain English (LC_ALL=C), whatever the person's language."""
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=LOOK_TIMEOUT_S, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        return done.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _logind_holds(child: subprocess.Popen) -> bool:
    """Whether logind lists the lock of `child` (a systemd-inhibit this process started)."""
    inhibit = shutil.which("systemd-inhibit")
    listing = _look([inhibit, "--list"]) if inhibit else None
    return listing is not None and logind_lists(listing, pid=child.pid, uid=os.getuid())


def _session_holds(child: subprocess.Popen) -> bool:
    """Whether the GNOME session lists an inhibitor of ECH0's against suspend, asked through gdbus: the inhibitors,
    then the application and the flags of each, newest first. No session, no gdbus or any answer that is not exactly
    the expected one is a no."""
    gdbus = shutil.which("gdbus")
    if not gdbus:
        return False
    ask = [gdbus, "call", "--session", "--dest", GNOME_BUS, "--object-path"]
    paths = gnome_inhibitors(_look([*ask, GNOME_PATH, "--method", GNOME_BUS + ".GetInhibitors"]) or "")
    for path in reversed(paths[-GNOME_LOOKS:]):
        if gnome_text(_look([*ask, path, "--method", GNOME_BUS + ".Inhibitor.GetAppId"]) or "") != WHO:
            continue
        flags = gnome_number(_look([*ask, path, "--method", GNOME_BUS + ".Inhibitor.GetFlags"]) or "")
        if flags is not None and flags & GNOME_SUSPEND:
            return True
    return False


def _holds(way: str, child: subprocess.Popen) -> bool:
    return _session_holds(child) if way == "session" else _logind_holds(child)


def holder(edition: str | None = None) -> str | None:
    """Who holds this computer awake while the wish is on: "app" (the Mac app's window and helper), "self" (this
    process' own call: Windows), "child" (a child process of this one: Linux, a Mac installed with the line) or None
    (nothing here can: the switch is not offered, and turning it on is refused).

    `edition` as ech0_plugin.platform.paths edition() gives it; without one, what setup told at start (set_edition).
    """
    edition = _edition() if edition is None else edition
    if sys.platform.startswith("win"):
        return "self"
    if sys.platform == "darwin":
        if edition != "installed":
            return "app"
        return "child" if child_argv() else None
    if sys.platform.startswith("linux") and edition in ("app", "installed"):
        return "child" if child_argv() else None
    return None


# What a child never inherits: the plugin's own secrets (the base's token, the key peers prove themselves with) and the
# Mac app's shutdown secret.
SECRET_VARIABLES = frozenset({"ECH0_BASE_TOKEN", "ECH0_PLUGIN_KEY", "ECH0_SHUTDOWN_TOKEN"})


def _child_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in SECRET_VARIABLES}


def _spawn(argv: list[str]) -> subprocess.Popen | None:
    try:
        # Its input is a pipe only this process holds (Python's pipes are not inherited by other children): when
        # this process ends, the pipe closes. stdout and stderr go nowhere: it has nothing to say to the person.
        return subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                env=_child_env())
    except OSError:
        return None


def _start_next() -> bool:
    """Start the next way not tried yet (the caller holds the lock and there is no child). False with none left."""
    global _child, _child_since, _way, _confirmed
    while _ways_left:
        way, argv = _ways_left.pop(0)
        child = _spawn(argv)
        if child is not None:
            _child, _child_since, _way, _confirmed = child, time.monotonic(), way, False
            return True
    return False


def _start_child() -> None:
    """Start the child unless one is alive. One that died (refused, or killed by someone) is cleared first. On Linux
    the start is then settled by a thread (`_settle`): `held()` says yes only after it saw the lock listed."""
    global _at_exit, _ways_left, _settled
    with _child_lock:
        if _child is not None and _child.poll() is None:
            return
        release()
        _ways_left = child_ways()
        if not _start_next():
            return
        if not _at_exit:
            atexit.register(release)
            _at_exit = True
        if _way == "caffeinate":
            return
        _settled = mark = threading.Event()
        threading.Thread(target=_settle, args=(mark,), name="keep-awake", daemon=True).start()


def _seen(child: subprocess.Popen, way: str) -> bool:
    """Whether the lock of `child` shows in the system's list within CONFIRM_S. A child that ended (the system said
    no) is a no at once."""
    limit = time.monotonic() + CONFIRM_S
    while child.poll() is None:
        if _holds(way, child):
            return child.poll() is None
        if time.monotonic() >= limit:
            return False
        time.sleep(CONFIRM_PAUSE_S)
    return False


def _settle(mark: threading.Event) -> None:
    """Linux: look for the lock of the child just started; when it is not there, end that child and try the next way.
    It stops when a lock was seen (`_confirmed`), when no way is left (no child), or when this start is no longer the
    current one (the switch went off, or it was started again: `mark` is not `_settled` any more)."""
    global _confirmed
    while True:
        with _child_lock:
            if _settled is not mark or _child is None or _way is None:
                mark.set()
                return
            child, way = _child, _way
        seen = _seen(child, way)
        with _child_lock:
            if _settled is not mark or _child is not child:
                mark.set()
                return
            if seen:
                _confirmed = True
                mark.set()
                return
            _end(child)
            if not _start_next():
                _clear()
                mark.set()
                return


def _clear() -> None:
    global _child, _way, _confirmed
    _child, _way, _confirmed = None, None, False


def _end(child: subprocess.Popen) -> None:
    """End `child` and wait until it is gone: close its input (the command ends by itself), then ask, then insist."""
    try:
        if child.stdin is not None:
            with contextlib.closing(child.stdin):
                pass
    except OSError:
        pass
    # caffeinate reads nothing, so it is asked at once; systemd-inhibit is given a moment to let go by itself.
    for ask, patience in ((None, 0.0 if sys.platform == "darwin" else 2.0), (child.terminate, 2.0), (child.kill, 2.0)):
        try:
            if ask is not None:
                ask()
            child.wait(timeout=patience)
            return
        except subprocess.TimeoutExpired:
            continue
        except OSError:
            return


def release() -> None:
    """End the child, if there is one, and wait until it is gone. A start still being settled is settled by this: the
    answer is no."""
    global _settled, _ways_left
    with _child_lock:
        child = _child
        mark, _settled, _ways_left = _settled, None, []
        _clear()
        if mark is not None:
            mark.set()
        if child is None:
            return
        _end(child)


def held(wait: float = 0.0) -> bool:
    """Whether the child is holding the computer awake now.

    A Mac (caffeinate): the child is alive. `wait`: how many seconds old it has to be before it is believed (MAC_GRACE
    at most); an older one is answered for at once.
    Linux: the child is alive and the system's list showed its lock (`_settle`). `wait`: how long this call may wait
    for that look to end; with none, a start not settled yet is a no."""
    child, way, mark = _child, _way, _settled
    if child is None:
        return False
    if way != "caffeinate":
        if mark is not None and wait > 0:
            mark.wait(timeout=wait)
        with _child_lock:
            return _confirmed and _child is not None and _child.poll() is None
    limit = _child_since + min(wait, MAC_GRACE)
    while True:
        if child.poll() is not None:
            return False
        if time.monotonic() >= limit:
            return True
        time.sleep(0.02)


def reportar(state: str, now: float | None = None) -> None:
    """What the Mac app said about its helper. An unknown state counts as an error."""
    _ayudante["estado"] = state if state in ESTADOS else "error"
    _ayudante["at"] = time.monotonic() if now is None else now


def ayudante(now: float | None = None) -> str | None:
    """The helper's state as the app said it, or None when the app has said nothing for a while (SIN_APP)."""
    now = time.monotonic() if now is None else now
    if _ayudante["estado"] is None or now - _ayudante["at"] > SIN_APP:
        return None
    return _ayudante["estado"]


def shutdown() -> None:
    """The plugin stops: end the child (Linux, a Mac installed with the line) and let go of Windows' request (the
    thread gets None, releases ES_SYSTEM_REQUIRED and ends). The wish stays saved: the next start applies it."""
    global _hilo
    release()
    with _arranque:
        if _hilo is not None and _hilo.is_alive():
            _cola.put(None)
            _hilo.join(timeout=2)
        _hilo = None
