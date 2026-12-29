"""The same cases against the fake (tests/fakes.py) and the real adapter (adapters/keep_awake.py): the fake the feature
tests use behaves as the computer's sleep does where it is about the wish and the helper's word."""

from __future__ import annotations

import pytest

from backend.adapters import keep_awake
from fakes import FakeSleep


@pytest.fixture(params=["fake", "real"])
def sleep(request, monkeypatch):
    if request.param == "fake":
        yield FakeSleep()
        return
    # Saving is also doing it on the real one; here only the wish and the helper are the contract.
    monkeypatch.setattr(keep_awake, "aplicar", lambda awake, edition=None: False)
    monkeypatch.setitem(keep_awake._ayudante, "estado", None)
    monkeypatch.setitem(keep_awake._ayudante, "at", 0.0)
    yield keep_awake


def test_no_wish_saved_reads_off(sleep, tmp_path):
    assert sleep.read_setting(tmp_path / "energia.json") is False


@pytest.mark.parametrize("value", [True, False])
def test_the_wish_reads_back_as_saved(sleep, tmp_path, value):
    path = tmp_path / "energia.json"
    sleep.save_setting(path, value, "app")
    assert sleep.read_setting(path) is value
    sleep.save_setting(path, not value, "app")
    assert sleep.read_setting(path) is (not value)


def test_the_helper_is_what_the_app_said_until_it_goes_quiet(sleep):
    assert sleep.ayudante(now=5.0) is None
    sleep.reportar("falta_aprobar", now=100.0)
    assert sleep.ayudante(now=110.0) == "falta_aprobar"
    assert sleep.ayudante(now=100.0 + keep_awake.SIN_APP + 1) is None
    sleep.reportar("inventado", now=200.0)
    assert sleep.ayudante(now=200.0) == "error"


def test_both_name_a_place_for_the_settings_and_a_grace(sleep):
    assert isinstance(sleep.AJUSTES, str) and sleep.AJUSTES
    assert isinstance(sleep.GRACE, float)
