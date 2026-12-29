"""domain/: the switch's rules and the Host check, with no computer behind them."""

from __future__ import annotations

import pytest

from backend.domain import keep_awake as rules
from backend.domain.hosts import loopback_host


@pytest.mark.parametrize("who, own, can", [("app", False, True), ("self", True, True), ("child", True, True),
                                           (None, False, False)])
def test_who_holds_it_decides_own_and_can(who, own, can):
    assert rules.describe(True, None, True, who) == {"awake": True, "helper": None, "mac": True, "own": own, "can": can}


def test_turning_it_on_with_nothing_to_hold_it_is_refused_before_saving():
    assert rules.refused_before_saving(True, None) is True
    assert rules.refused_before_saving(False, None) is False
    assert rules.refused_before_saving(True, "child") is False
    assert rules.cannot("ok") == {"awake": False, "helper": "ok", "cannot": True}


def test_what_the_journal_says():
    assert rules.said(True) == rules.SAID_ON and rules.said(False) == rules.SAID_OFF


def test_the_helpers_word_lasts_until_the_app_goes_quiet():
    assert rules.reported("ok") == "ok" and rules.reported("x") == "error"
    assert rules.helper_now("ok", 10.0, 10.0 + rules.NO_APP_AFTER) == "ok"
    assert rules.helper_now("ok", 10.0, 10.0 + rules.NO_APP_AFTER + 0.1) is None
    assert rules.helper_now(None, 0.0, 0.0) is None


@pytest.mark.parametrize("host, ok", [(None, True), ("127.0.0.1:8765", True), ("localhost", True), ("[::1]:8765", True),
                                      ("::1", True), ("example.com", False), ("127.0.0.1.evil:80", False)])
def test_only_this_computers_names_are_loopback(host, ok):
    assert loopback_host(host) is ok
