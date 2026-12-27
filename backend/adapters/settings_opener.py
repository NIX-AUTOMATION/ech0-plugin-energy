"""Open the system's settings at a section (moved from the core's capabilities/mac/routes.py `abrir_ajustes`).

A separate process and no waiting: `open` returns at once and the caller does not hang. Windows has no `open`: there
the equivalent is `os.startfile` on an `ms-settings:` address, which is what the shell does on a double click. A URL the
system cannot open raises OSError there; it is not a failure of the caller. Off a Mac and Windows there are no such
addresses: nothing is opened (the screen hides the button).

`ECH0_NO_DESKTOP=1` (set by the checks for every plugin they start, SEAMS.md 16:41): nothing is opened, and the caller
answers as if it had been.
"""

from __future__ import annotations

import os
import subprocess
import sys

from ech0_plugin.platform import desktop


def no_desktop() -> bool:
    """Whether nothing may show on the person's screen (a test or a check runs this process): the runtime's switch."""
    return not desktop.allowed()


def open_settings(url: str) -> None:
    if no_desktop():
        return
    if sys.platform.startswith("win"):
        try:
            os.startfile(url)  # type: ignore[attr-defined]  # Windows only
        except (OSError, ValueError):
            pass
        return
    if sys.platform != "darwin":
        return
    subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
