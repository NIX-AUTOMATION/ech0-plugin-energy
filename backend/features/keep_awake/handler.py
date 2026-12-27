"""`nix.energy` v1: `keep_awake.get`, `keep_awake.set`, `keep_awake.open_settings` (0.35.0's `ech0.system` operations of
the same names, with the same arguments and answers; moved from the core's app/system_contract.py).

`own` (ECH0 itself holds the computer awake here, so the screen draws the switch with no helper to approve and no
«plugged in» line): Windows (this process' own call) and Linux or a Mac installed with the line (a child process). There
`held` says whether it is holding now, so a wish left on that nothing holds is never shown as «on»: on a Mac the child
is alive; on Linux the child is alive and the system's own list showed its lock. `can` (added inside v1): something on
this computer holds it while the wish is on (the old `capabilities.get` `keep_awake` bit, which nix-ui reads here).
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

from ech0_plugin import Invalid

from ...ports import Journal, Sleep

SAID_ON = "mantener la computadora despierta: sí"
SAID_OFF = "mantener la computadora despierta: no"
SAID_REFUSED = "mantener la computadora despierta: esta computadora no lo permitió"


class KeepAwake:
    def __init__(self, sleep: Sleep, path: Path, edition: Callable[[], str], journal: Journal,
                 open_settings: Callable[[str], None]) -> None:
        self.sleep = sleep
        self.path = Path(path)
        self.edition = edition
        self.journal = journal
        self.open_settings_url = open_settings

    def get(self) -> dict:
        who = self.sleep.holder(self.edition())
        answer = {"awake": self.sleep.read_setting(self.path), "helper": self.sleep.ayudante(),
                  "mac": sys.platform == "darwin", "own": who in ("self", "child"), "can": who is not None}
        if who == "child":
            answer["held"] = self.sleep.held()
        return answer

    def set(self, on: object = None) -> dict:
        if not isinstance(on, bool):
            raise Invalid("on tiene que ser true o false")
        edition = self.edition()
        who = self.sleep.holder(edition)
        # `cannot` (added inside v1): this computer cannot do it, and the wish stays off. Where nothing here holds it
        # (no systemd-inhibit, Linux inside Windows, a container) nothing is saved; where the child is refused by the
        # system, or on Linux its lock does not show in the system's list (within GRACE), the wish is put back to off.
        if on and who is None:
            return {"awake": False, "helper": self.sleep.ayudante(), "cannot": True}
        self.sleep.save_setting(self.path, on, edition)
        if on and who == "child" and not self.sleep.held(wait=self.sleep.GRACE):
            self.sleep.save_setting(self.path, False, edition)
            self.journal.append("panel", SAID_REFUSED)
            return {"awake": False, "helper": self.sleep.ayudante(), "cannot": True}
        self.journal.append("panel", SAID_ON if on else SAID_OFF)
        return {"awake": on, "helper": self.sleep.ayudante()}

    def open_settings(self) -> dict:
        self.open_settings_url(self.sleep.AJUSTES)
        return {"ok": True}

    def table(self) -> dict:
        return {"keep_awake.get": self.get, "keep_awake.set": self.set,
                "keep_awake.open_settings": self.open_settings}
