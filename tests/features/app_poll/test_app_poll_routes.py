"""features/app_poll over fakes: the Mac app's poll and the owner's routes, with the door's answer handed in."""

from __future__ import annotations

from pathlib import Path

from backend.features.app_poll.routes import Routes
from backend.features.keep_awake.handler import KeepAwake
from ech0_plugin.server import Request
from fakes import FakeJournal, FakeSleep


def _routes(requester=None, token="s3cret"):
    sleep, journal = FakeSleep(), FakeJournal()
    feature = KeepAwake(sleep, Path("energia.json"), lambda: "app", journal, lambda url: None)
    return Routes(requester or (lambda headers: None), feature, token=lambda: token), sleep, journal


def _request(method, path, headers=None, body=b""):
    return Request(method=method, path=path.split("?")[0], query=_query(path), headers=headers or {}, body=body)


def _query(path):
    from urllib.parse import parse_qs, urlsplit
    return parse_qs(urlsplit(path).query)


def test_the_apps_poll_needs_its_secret_and_reports_the_helper():
    routes, sleep, _ = _routes()
    assert routes(_request("GET", "/energia/app?helper=ok", {"x-ech0-shutdown": "no", "host": "127.0.0.1"}))[0] == 403
    status, _, body = routes(_request("GET", "/energia/app?helper=ok", {"x-ech0-shutdown": "s3cret", "host": "127.0.0.1"}))
    assert status == 200 and body == '{"awake": false}'
    assert sleep.ayudante() == "ok"


def test_the_owner_sets_the_wish_with_a_click_and_it_is_journaled():
    owner = {"who": "owner", "via": "panel", "click": True}
    routes, sleep, journal = _routes(lambda headers: owner)
    status, _, _ = routes(_request("POST", "/energia", {"content-type": "application/json"}, b'{"awake": true}'))
    assert status == 200 and sleep.read_setting(Path("energia.json")) is True
    assert journal.said == ["mantener la computadora despierta: sí"]


def test_nobody_vouched_for_is_asked_to_sign_in():
    routes, _, _ = _routes()
    assert routes(_request("GET", "/energia"))[0] == 401
