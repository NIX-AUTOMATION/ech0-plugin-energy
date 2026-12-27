"""SEAMS.md 15:45 R2.4: the road from a screen (/api/c/...) reaches only what connector.json describes for
`screens`. These are exactly the operations this plugin's screens and nix-ui's screens ask for; nothing else is
described for a screen (an operation meant for plugins lists only `*` or `+`). SEAMS.md 16:40: an operation with
no `callers` at all is for the screens, as in 0.35.0 (a connector kept from 0.35.0 stays whole)."""

import json
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


def test_the_screens_reach_exactly_what_they_ask_for():
    connector = json.loads((PLUGIN / "connector.json").read_text(encoding="utf-8"))
    reach = sorted(c["name"] + " " + o["name"] for c in connector["contracts"] for o in c["operations"]
                   if "screens" in o.get("callers", ["screens"]))
    wanted = sorted(f"{c} {o}" for c, o in WANTED)
    assert reach == wanted


WANTED = [('nix.energy', 'keep_awake.get'), ('nix.energy', 'keep_awake.set'), ('nix.energy', 'keep_awake.open_settings')]
