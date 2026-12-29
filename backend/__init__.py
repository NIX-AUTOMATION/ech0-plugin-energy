"""Energía by NIX (Plugin API 4): keeps the computer awake while the person wants it, on the three systems.

It provides `nix.energy` v1 (`keep_awake.get`, `keep_awake.set`, `keep_awake.open_settings`: the names 0.35.0's
`ech0.system` had) and serves `/energia*` (the Mac app's poll `/energia/app`, and the panel's old owner routes). The wish
is `<home>/energia.json`, the same file as before. At start it applies the saved wish (what app/http.py did at boot):
on Windows this process holds the computer awake itself; on Linux and on a Mac installed with the line a child process
holds it; in the Mac app the app does, polling here. At stop the child ends and Windows' request is released.

Shape: domain/ (the switch's rules and how the system's lists are read, pure), ports/ (what the features need),
adapters/ (the computer's sleep, the settings), features/keep_awake (the contract) and features/app_poll (the routes),
which never import each other. This entry point is the only place that reads `ctx` and wires them.
"""

from __future__ import annotations

from pathlib import Path

from ech0_plugin.platform import door, journal, paths

from .adapters import keep_awake
from .adapters.settings_opener import open_settings
from .features.app_poll.routes import Routes
from .features.keep_awake.handler import KeepAwake

CONTRACT = "nix.energy"
SETTING_FILE = "energia.json"


def make(ctx, sleep=keep_awake, edition=None, opener=None) -> KeepAwake:
    """The contract's feature over this home. The edition and the opener are looked up here (tests replace them)."""
    return KeepAwake(sleep, Path(ctx.home) / SETTING_FILE, edition or paths.edition, journal.bound(ctx),
                     opener or open_settings)


def setup(ctx):
    feature = make(ctx)
    keep_awake.set_edition(paths.edition)
    try:
        keep_awake.aplicar(keep_awake.read_setting(feature.path))
    except Exception as err:  # boundary: process — the system's sleep; the plugin serves its switch anyway
        ctx.log.warning(f"energy: the saved wish could not be applied at start ({type(err).__name__})")
    ctx.provide(CONTRACT, 1, feature.table())
    ctx.serve("/energia", Routes(lambda headers: door.requester(ctx, headers), feature))
    ctx.on_stop(keep_awake.shutdown)
    ctx.log.info(f"{ctx.name} {ctx.version} up: serving {CONTRACT} v1 and /energia")
    return None
