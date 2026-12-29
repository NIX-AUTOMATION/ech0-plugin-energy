"""What energy's features need from outside, as Protocols. The entry point (backend/__init__.py) wires them: the
computer's sleep is adapters/keep_awake.py (a module), the settings adapters/settings_opener.py, the journal
`ech0_plugin.platform.journal` (nix.journal v1, else the plugin's own log)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class Sleep(Protocol):
    """adapters/keep_awake.py, as the features use it."""

    AJUSTES: str
    GRACE: float

    def holder(self, edition: str | None = None) -> str | None: ...

    def held(self, wait: float = 0.0) -> bool: ...

    def read_setting(self, path: Path) -> bool: ...

    def save_setting(self, path: Path, awake: bool, edition: str | None = None) -> None: ...

    def ayudante(self, now: float | None = None) -> str | None: ...

    def reportar(self, state: str, now: float | None = None) -> None: ...


class Requester(Protocol):
    """Who forwarded a request to the plugin's routes, from its headers: `ech0_plugin.platform.door.requester` over this
    plugin's ctx (None when no door vouches for it)."""

    def __call__(self, headers: object) -> dict | None: ...


class Journal(Protocol):
    def append(self, kind: str, detail: str, project: str | None = None) -> None: ...
