"""SEAMS.md 16:41: the fence in conftest.py is there (nothing of a test shows on the person's screen)."""


def test_the_fence_is_there():
    from ech0_plugin.testing import assert_desktop_fenced

    assert_desktop_fenced()


def test_the_settings_opener_shows_nothing_under_no_desktop(monkeypatch):
    from backend.adapters import settings_opener

    ran = []
    monkeypatch.setattr(settings_opener.subprocess, "Popen", lambda *a, **kw: ran.append(a))
    monkeypatch.setattr(settings_opener.sys, "platform", "darwin")
    settings_opener.open_settings("x-apple.systempreferences:com.apple.preference.security")
    assert ran == []
