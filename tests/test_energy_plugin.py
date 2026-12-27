"""Energía 1.0.0 under Plugin API 4: its ficha, `nix.energy` v1 over the wire, its routes as Entrada forwards them
(`ECH0-Caller`, `ECH0-Requester`), the Mac app's poll with its secret, the saved wish applied at start, and the plugin
as a real process. The routes' cases and the start's are 0.35.0's.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

from ech0_plugin import Invalid
from ech0_plugin.credential import credential, parse_key
from ech0_plugin.platform.door import encode
from ech0_plugin.runtime import load_setup
from ech0_plugin.testing import Harness

PLUGIN = Path(__file__).resolve().parents[1]
NAME = "energy"
VERSION = json.loads((PLUGIN / "ech0.json").read_text(encoding="utf-8"))["version"]  # bumped at each install
TOKEN = "tok-app"
OWNER = {"who": "owner", "via": "panel", "click": True, "session": None, "agent": None, "off_computer": False}
DOOR_TABLE = {"nix.entry@1": {"panel.hosts": lambda: {}}}
REMOTE = {"who": "owner", "via": "tunnel", "click": True, "session": "s1", "agent": None, "off_computer": False}


def _ficha() -> dict:
    return json.loads((PLUGIN / "ech0.json").read_text(encoding="utf-8"))


def presented(h, caller: str) -> str:
    return credential(parse_key(h.environment()["ECH0_PLUGIN_KEY"]), caller)


def ask(h, method, path, body=None, requester=OWNER, caller="nix-tunnel", headers=None):
    """A request as Entrada forwards it."""
    sent = dict(headers or {})
    if caller is not None:
        sent["ECH0-Caller"] = f"{caller} {presented(h, caller)}"
    if requester is not None:
        sent["ECH0-Requester"] = encode(requester)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        sent["Content-Type"] = "application/json"
    return h.request(method, path, data, sent)


def as_json(answer):
    return json.loads(answer[2] or b"{}")


def _setup_with(opened: list, edition: str = "app", applied: list | None = None):
    """The plugin's own setup, its settings opener and edition replaced (nothing opens on this computer)."""
    for name in [m for m in sys.modules if m == "backend" or m.startswith("backend.")]:
        del sys.modules[name]
    setup = load_setup(PLUGIN)
    backend = sys.modules["backend"]
    backend.open_settings = opened.append
    backend.paths = type("P", (), {"edition": staticmethod(lambda root=None: edition)})()
    if applied is not None:
        ka = sys.modules["backend.adapters.keep_awake"]
        real = ka.aplicar
        ka.aplicar = lambda awake, edition=None: (applied.append((awake, ka._edition())), False)[1]
        ka._real_aplicar = real
    return setup


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    monkeypatch.setenv("ECH0_SHUTDOWN_TOKEN", TOKEN)
    opened: list = []
    lines: list = []
    def write(**args):
        lines.extend(args["lines"])
        return {"written": len(args["lines"])}

    peers = {"nix.journal@1": {"write": write}}
    with Harness(PLUGIN, peers=peers, home=tmp_path, setup=_setup_with(opened)) as h:
        h.add_peer("nix-tunnel", DOOR_TABLE)  # the principal door, as in the set (SEAMS.md 14:28)
        h.opened, h.lines = opened, lines
        yield h


def test_the_ficha_is_api_4_and_names_its_contract_and_routes():
    ficha = _ficha()
    assert (ficha["name"], ficha["version"], ficha["api"], ficha["ech0"]) == (NAME, VERSION, 4, "0.35.0")
    assert ficha["title"] == {"es": "Energía", "en": "Energy"}
    assert ficha["start"] == {"runtime": "python", "args": ["-m", "ech0_plugin"]}
    assert ficha["provides"] == [["nix.energy", 1]]
    assert ficha["consumes"] == [["nix.journal", 1, "optional"]]
    # The door knows /energia/app is a stream from its own list (nix-tunnel 16:47): the ficha has no stream field.
    # A prefix, not an exact path: the store takes {prefix, gate} only (nix-trust api4). The longest prefix wins at the
    # door, and the handler serves exactly /energia/app without the owner and asks for the owner under it.
    assert ficha["http"] == [{"prefix": "/energia/app", "gate": "public"}, {"prefix": "/energia", "gate": "owner"}]
    assert ficha["platforms"] == ["macos", "linux", "windows"]
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", ficha["name"]) and ficha["name"] == PLUGIN.name
    for text in (ficha["summary"]["es"], ficha["description"]["es"]):
        assert "Mac" not in text.replace("Mantener", "")  # «tu computadora», never «Mac»
        assert "nix.energy" not in text and "energy" not in text  # no internal name in what a person reads


def test_the_contract_over_the_wire(plugin):
    got = plugin.call("nix.energy", 1, "keep_awake.get")
    assert got["awake"] is False and got["helper"] is None and isinstance(got["own"], bool)
    assert got["mac"] is (sys.platform == "darwin") and isinstance(got["can"], bool)
    with pytest.raises(Invalid):
        plugin.call("nix.energy", 1, "keep_awake.set", {"on": "sí"})
    assert plugin.call("nix.energy", 1, "keep_awake.open_settings") == {"ok": True}
    assert plugin.opened == [sys.modules["backend.adapters.keep_awake"].AJUSTES]


@pytest.mark.skipif(sys.platform != "darwin", reason="the Mac app's edition holds it from its window")
def test_the_switch_saves_the_wish_and_journals_it(plugin, tmp_path):
    assert plugin.call("nix.energy", 1, "keep_awake.set", {"on": True}) == {"awake": True, "helper": None}
    assert (tmp_path / "energia.json").read_text() == '{"awake": true}\n'
    assert plugin.call("nix.energy", 1, "keep_awake.get")["awake"] is True
    assert plugin.call("nix.energy", 1, "keep_awake.set", {"on": False}) == {"awake": False, "helper": None}
    plugin.wait_until(lambda: len(plugin.lines) == 2)
    assert [(l["kind"], l["detail"]) for l in plugin.lines] == [
        ("panel", "mantener la computadora despierta: sí"), ("panel", "mantener la computadora despierta: no")]


def test_the_owner_routes_as_entrada_forwards_them(plugin, tmp_path):
    assert as_json(ask(plugin, "GET", "/energia"))["awake"] is False
    assert as_json(ask(plugin, "POST", "/energia", {"awake": True}))["awake"] is True
    assert (tmp_path / "energia.json").read_text() == '{"awake": true}\n'
    assert ask(plugin, "POST", "/energia", {"awake": "sí"})[0] == 400
    # The Mac app asks with its secret and says how its helper is.
    status, _, body = ask(plugin, "GET", "/energia/app?helper=falta_aprobar", caller=None, requester=None,
                          headers={"X-ECH0-Shutdown": TOKEN})
    assert status == 200 and json.loads(body) == {"awake": True}
    assert as_json(ask(plugin, "GET", "/energia"))["helper"] == "falta_aprobar"
    assert plugin.call("nix.energy", 1, "keep_awake.get")["helper"] == "falta_aprobar"
    assert ask(plugin, "GET", "/energia/app", caller=None, requester=None, headers={"X-ECH0-Shutdown": "otro"})[0] == 403
    assert as_json(ask(plugin, "POST", "/energia/ajustes", {}))["ok"] is True
    assert plugin.opened == [sys.modules["backend.adapters.keep_awake"].AJUSTES]


def test_the_app_polls_through_entrada_without_an_account(plugin):
    """Without an account the panel asks to sign in, but the native app keeps asking."""
    status, _, body = ask(plugin, "GET", "/energia/app", headers={"X-ECH0-Shutdown": TOKEN})
    assert status == 200 and json.loads(body) == {"awake": False}


def test_the_apps_route_is_never_reached_from_outside(plugin):
    assert ask(plugin, "GET", "/energia/app", requester=REMOTE, headers={"X-ECH0-Shutdown": TOKEN})[0] == 403
    forged = {"ECH0-Caller": "nix-tunnel " + "0" * 64, "X-ECH0-Shutdown": TOKEN}
    assert plugin.request("GET", "/energia/app", None, forged)[0] == 403
    assert plugin.request("GET", "/energia/app", None, {"X-ECH0-Shutdown": TOKEN, "Host": "evil.example"})[0] == 403
    assert plugin.request("GET", "/energia/app", None, {})[0] == 403


def test_the_owner_routes_need_entradas_credential(plugin):
    assert plugin.request("GET", "/energia", None, {})[0] == 401
    assert plugin.request("POST", "/energia", b'{"awake": true}', {"ECH0-Caller": "nix-tunnel " + "0" * 64})[0] == 401


def test_the_settings_open_only_from_this_computer(plugin):
    assert ask(plugin, "POST", "/energia/ajustes", {}, requester=REMOTE)[0] == 404
    assert plugin.opened == []


def test_with_no_secret_the_apps_route_does_not_exist(tmp_path, monkeypatch):
    """A checkout or an installed edition: the app is not there and the route answers 403 to anyone."""
    monkeypatch.delenv("ECH0_SHUTDOWN_TOKEN", raising=False)
    with Harness(PLUGIN, home=tmp_path, setup=_setup_with([])) as h:
        assert h.request("GET", "/energia/app", None, {"X-ECH0-Shutdown": ""})[0] == 403


def test_the_start_tells_the_edition_before_it_applies_the_saved_wish(tmp_path):
    """At start, set_edition first, so a wish left on is held again after a restart."""
    (tmp_path / "energia.json").write_text('{"awake": true}\n')
    applied: list = []
    with Harness(PLUGIN, home=tmp_path, setup=_setup_with([], edition="installed", applied=applied)) as h:
        assert h.state == "ready"
    assert applied == [(True, "installed")]  # the edition was told first, then the saved wish applied


def test_it_runs_as_a_real_process_and_stops_cleanly(tmp_path):
    h = Harness(PLUGIN, home=tmp_path, mode="process", env={"ECH0_SHUTDOWN_TOKEN": TOKEN})
    with h:
        status, _, body = h.request("GET", "/ech0/health")
        assert status == 200 and json.loads(body) == {"ok": True, "name": NAME, "version": VERSION}
        got = h.call("nix.energy", 1, "keep_awake.get")
        assert set(got) >= {"awake", "helper", "mac", "own", "can"}
        with pytest.raises(Invalid):
            h.call("nix.energy", 1, "keep_awake.set", {"on": None})
        status, _, body = h.request("GET", "/energia/app?helper=ok", None, {"X-ECH0-Shutdown": TOKEN})
        assert status == 200 and json.loads(body) == {"awake": False}
        assert h.call("nix.energy", 1, "keep_awake.get")["helper"] == "ok"
        assert h.request("GET", "/energia", None, {})[0] == 401
    assert h.process is not None and h.process.returncode == 0
    assert f"energy {VERSION} up" in h.log()


def test_only_the_door_speaks_for_the_person(plugin, tmp_path):
    """Audit A30 / SEAMS.md 14:28: another plugin's own credential, however valid, does not make its `ECH0-Requester`
    the person's. Only the door's (the shared check `ech0_plugin.platform.door`) counts."""
    assert ask(plugin, "GET", "/energia", caller="nix-feed")[0] == 401
    assert ask(plugin, "POST", "/energia", {"awake": True}, caller="nix-feed")[0] == 401
    assert not (tmp_path / "energia.json").exists()
    assert ask(plugin, "GET", "/energia/app", caller="nix-feed", headers={"X-ECH0-Shutdown": TOKEN})[0] == 403
    # The door saying "outside" is not the owner either; an unreadable requester is nobody's.
    outside = {"who": "outside", "via": "tunnel", "click": False, "session": None, "agent": None, "off_computer": True}
    assert ask(plugin, "GET", "/energia", requester=outside)[0] == 401
    assert ask(plugin, "GET", "/energia", requester=None)[0] == 401


def test_the_writes_need_the_persons_click(plugin, tmp_path):
    """SEAMS.md 14:33: a write that changes what the person chose needs `click: true`, also on a plugin's own route."""
    no_click = dict(OWNER, click=False)
    answer = ask(plugin, "POST", "/energia", {"awake": True}, requester=no_click)
    assert answer[0] == 403 and as_json(answer)["problem"] == "not_from_panel"
    assert not (tmp_path / "energia.json").exists()
    assert ask(plugin, "POST", "/energia/ajustes", {}, requester=no_click)[0] == 403
    assert plugin.opened == []
    assert ask(plugin, "GET", "/energia", requester=no_click)[0] == 200  # reading needs no click


def test_a_second_door_that_was_not_chosen_is_not_believed(plugin):
    """Audit A30: any installed plugin may provide `nix.entry@1`; only the principal is the door."""
    plugin.add_peer("second-door", DOOR_TABLE)
    assert ask(plugin, "GET", "/energia")[0] == 200  # the principal (nix-tunnel) still is
    assert ask(plugin, "GET", "/energia", caller="second-door")[0] == 401
    plugin.principals["nix.entry@1"] = "second-door"
    plugin.push()
    assert ask(plugin, "GET", "/energia", caller="second-door")[0] == 200
    assert ask(plugin, "GET", "/energia")[0] == 401
