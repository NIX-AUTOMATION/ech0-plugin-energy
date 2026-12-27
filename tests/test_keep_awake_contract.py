"""`nix.energy` v1 over fakes of the computer's sleep: who holds it on each system and edition, what the switch saves and
says, and Windows' own thread (SetThreadExecutionState).
0.35.0's cases of keep_awake.get / keep_awake.set, Windows' «mantener la máquina despierta» and the helper's states.
"""

from __future__ import annotations

import queue
import sys

import pytest

from backend.adapters import keep_awake
from backend.features.keep_awake.handler import KeepAwake
from ech0_plugin import Invalid


class _Journal:
    def __init__(self):
        self.said = []

    def append(self, kind, detail, project=None):
        self.said.append(detail)


class _Wish:
    """keep_awake's file and child, written down instead of done."""

    def __init__(self, monkeypatch, holds, edition="installed"):
        self.saved, self.waited, self.opened = [], [], []
        self.edition = edition
        monkeypatch.setattr(keep_awake, "save_setting", lambda path, on, edition=None: self.saved.append((path.name, on, edition)))
        monkeypatch.setattr(keep_awake, "held", lambda wait=0.0: (self.waited.append(wait), holds)[1])
        monkeypatch.setattr(keep_awake, "ayudante", lambda: None)
        self.journal = _Journal()
        self.energy = KeepAwake(keep_awake, __import__("pathlib").Path("energia.json"), lambda: self.edition,
                                self.journal, self.opened.append)

    @property
    def said(self):
        return self.journal.said


def _energy(monkeypatch, edition, awake=True, held=False):
    monkeypatch.setattr(keep_awake, "read_setting", lambda path: awake)
    monkeypatch.setattr(keep_awake, "ayudante", lambda: None)
    monkeypatch.setattr(keep_awake, "held", lambda wait=0.0: held)
    box = {"edition": edition}
    energy = KeepAwake(keep_awake, __import__("pathlib").Path("unused"), lambda: box["edition"], _Journal(), lambda u: None)
    return energy, box


def test_keep_awake_is_the_mac_apps_and_an_installed_mac_holds_it_itself(monkeypatch):
    """The Mac app holds the computer awake from its window (it polls /energia/app). Installed with the line there is
    no window: ECH0 holds it itself with a child process (caffeinate), so the switch is real there too and
    keep_awake.get says `own`, and `held`: whether that child is alive now. `can` is the old capability bit."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(keep_awake, "child_argv", lambda **kw: ["/usr/bin/caffeinate", "-i", "-w", "1"])
    energy, box = _energy(monkeypatch, "app")
    assert energy.get() == {"awake": True, "helper": None, "mac": True, "own": False, "can": True}
    box["edition"] = "installed"
    assert energy.get() == {"awake": True, "helper": None, "mac": True, "own": True, "can": True, "held": False}
    monkeypatch.setattr(keep_awake, "held", lambda wait=0.0: True)
    assert energy.get() == {"awake": True, "helper": None, "mac": True, "own": True, "can": True, "held": True}


def test_windows_holds_the_computer_awake_itself_and_says_so(monkeypatch):
    """On Windows the plugin holds the computer awake itself (aplicar, at start and on every save), so the switch is
    real there: `can` and `own`. The Mac app's answer keeps `own` false (its window and helper hold it)."""
    monkeypatch.setattr(sys, "platform", "win32")
    energy, box = _energy(monkeypatch, "installed")
    assert energy.get() == {"awake": True, "helper": None, "mac": False, "own": True, "can": True}
    monkeypatch.setattr(sys, "platform", "darwin")
    box["edition"] = "app"
    assert energy.get() == {"awake": True, "helper": None, "mac": True, "own": False, "can": True}


def test_linux_holds_the_computer_awake_itself_where_systemd_inhibit_is(monkeypatch):
    """Linux: a child process of systemd-inhibit, so where that command is `can` is true and keep_awake.get says
    `own` and `held`. Where it is not (or inside Windows, or in a container) nothing here can do it."""
    monkeypatch.setattr(sys, "platform", "linux")
    energy, box = _energy(monkeypatch, "installed", awake=False)
    monkeypatch.setattr(keep_awake, "child_argv", lambda **kw: ["/usr/bin/systemd-inhibit"])
    assert energy.get() == {"awake": False, "helper": None, "mac": False, "own": True, "can": True, "held": False}
    box["edition"] = "docker"
    assert energy.get() == {"awake": False, "helper": None, "mac": False, "own": False, "can": False}
    box["edition"] = "installed"
    monkeypatch.setattr(keep_awake, "child_argv", lambda **kw: None)
    assert energy.get() == {"awake": False, "helper": None, "mac": False, "own": False, "can": False}


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_turning_it_on_starts_the_child_and_answers_once_it_holds(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(keep_awake, "child_argv", lambda **kw: ["x"])
    wish = _Wish(monkeypatch, holds=True)
    assert wish.energy.set(on=True) == {"awake": True, "helper": None}
    assert wish.saved == [("energia.json", True, "installed")]
    assert wish.waited == [keep_awake.GRACE]  # the system's answer is waited for before «awake»
    assert wish.energy.set(on=False) == {"awake": False, "helper": None}
    assert wish.saved[-1] == ("energia.json", False, "installed")
    assert wish.said == ["mantener la computadora despierta: sí", "mantener la computadora despierta: no"]


def test_a_system_that_refuses_leaves_the_switch_off_and_says_so(monkeypatch):
    """systemd-inhibit is there but the system says no: the wish is not left on, the answer says `cannot`."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(keep_awake, "child_argv", lambda **kw: ["x"])
    wish = _Wish(monkeypatch, holds=False)
    assert wish.energy.set(on=True) == {"awake": False, "helper": None, "cannot": True}
    assert wish.saved == [("energia.json", True, "installed"), ("energia.json", False, "installed")]
    assert wish.said == ["mantener la computadora despierta: esta computadora no lo permitió"]


@pytest.mark.parametrize("edition", ["installed", "docker"])
def test_where_nothing_can_hold_it_turning_it_on_is_not_saved(monkeypatch, edition):
    """No systemd-inhibit, or a container: a call made by hand does not leave a wish on that nothing fulfils."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(keep_awake, "child_argv", lambda **kw: None if edition == "installed" else ["x"])
    wish = _Wish(monkeypatch, holds=False, edition=edition)
    assert wish.energy.set(on=True) == {"awake": False, "helper": None, "cannot": True}
    assert wish.saved == [] and wish.waited == []
    assert wish.energy.set(on=False) == {"awake": False, "helper": None}
    assert wish.saved == [("energia.json", False, edition)]


@pytest.mark.parametrize("platform, edition", [("darwin", "app"), ("win32", "installed")])
def test_the_mac_app_and_windows_save_the_wish_as_before(monkeypatch, platform, edition):
    monkeypatch.setattr(sys, "platform", platform)
    wish = _Wish(monkeypatch, holds=False, edition=edition)
    assert wish.energy.set(on=True) == {"awake": True, "helper": None}
    assert wish.saved == [("energia.json", True, edition)] and wish.waited == []


@pytest.mark.parametrize("value", [None, "sí", 1, "true"])
def test_the_switch_takes_only_true_or_false(monkeypatch, value):
    wish = _Wish(monkeypatch, holds=True)
    with pytest.raises(Invalid, match="on tiene que ser true o false"):
        wish.energy.set(on=value)
    assert wish.saved == []


def test_open_settings_opens_where_it_is_useful(monkeypatch):
    wish = _Wish(monkeypatch, holds=True)
    assert wish.energy.open_settings() == {"ok": True}
    assert wish.opened == [keep_awake.AJUSTES]


def test_the_helper_states_the_app_reports():
    keep_awake.reportar("ok", now=100.0)
    assert keep_awake.ayudante(now=110.0) == "ok"
    assert keep_awake.ayudante(now=100.0 + keep_awake.SIN_APP + 1) is None
    keep_awake.reportar("inventado", now=200.0)
    assert keep_awake.ayudante(now=200.0) == "error"
    keep_awake._ayudante.update({"estado": None, "at": 0.0})


# ── Windows: this process' own thread ───────────────────────────────────────

class _Kernel32:
    """A stand-in for `SetThreadExecutionState`: it writes down what it was asked."""

    def __init__(self):
        self.flags = []

    def SetThreadExecutionState(self, flags):  # noqa: N802 — Windows' name
        self.flags.append(flags)
        return 0


def _loop(*orders):
    api, q = _Kernel32(), queue.Queue()
    for order in orders:
        q.put(order)
    keep_awake._bucle(api, q)
    return api.flags


def test_awake_sets_continuous_and_system_required():
    assert _loop(True, None) == [keep_awake.ES_CONTINUOUS | keep_awake.ES_SYSTEM_REQUIRED, keep_awake.ES_CONTINUOUS]


def test_turning_it_off_releases_the_request():
    # On, off. And nothing at the end: it was already released.
    assert _loop(True, False, None) == [keep_awake.ES_CONTINUOUS | keep_awake.ES_SYSTEM_REQUIRED,
                                        keep_awake.ES_CONTINUOUS]


def test_asking_the_same_twice_does_not_call_again():
    """ES_CONTINUOUS is a state, not a heartbeat: repeating it adds nothing."""
    assert _loop(True, True, True, None) == [keep_awake.ES_CONTINUOUS | keep_awake.ES_SYSTEM_REQUIRED,
                                             keep_awake.ES_CONTINUOUS]


def test_on_a_mac_with_the_app_this_process_does_not_hold_it(monkeypatch):
    """The native app does, and it can also ask its helper for `pmset disablesleep`."""
    monkeypatch.setattr(sys, "platform", "darwin")
    assert keep_awake._api() is None
    assert keep_awake.aplicar(True, "app") is False


def test_saving_also_does_it(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(keep_awake, "aplicar", lambda awake: asked.append(awake))
    keep_awake.save_setting(tmp_path / "energia.json", True)
    assert keep_awake.read_setting(tmp_path / "energia.json") is True
    assert (tmp_path / "energia.json").stat().st_mode & 0o777 == 0o600
    assert asked == [True]


def test_shutdown_releases_windows_request_and_ends_its_thread(monkeypatch):
    api = _Kernel32()
    monkeypatch.setattr(keep_awake, "_api", lambda: api)
    monkeypatch.setattr(keep_awake, "_cola", queue.Queue())
    monkeypatch.setattr(keep_awake, "_hilo", None)
    assert keep_awake.aplicar(True) is True
    keep_awake.shutdown()
    assert keep_awake._hilo is None
    assert api.flags == [keep_awake.ES_CONTINUOUS | keep_awake.ES_SYSTEM_REQUIRED, keep_awake.ES_CONTINUOUS]


def test_the_settings_lead_where_they_are_useful_on_each_system():
    if sys.platform.startswith("win"):
        assert keep_awake.AJUSTES == "ms-settings:powersleep"
    else:
        assert keep_awake.AJUSTES.startswith("x-apple.systempreferences:")


def test_a_child_never_inherits_the_plugins_secrets(monkeypatch):
    for name in ("ECH0_BASE_TOKEN", "ECH0_PLUGIN_KEY", "ECH0_SHUTDOWN_TOKEN"):
        monkeypatch.setenv(name, "secret")
    monkeypatch.setenv("ECH0_HOME", "/tmp/h")
    env = keep_awake._child_env()
    assert not {"ECH0_BASE_TOKEN", "ECH0_PLUGIN_KEY", "ECH0_SHUTDOWN_TOKEN"} & set(env)
    assert env["ECH0_HOME"] == "/tmp/h"
