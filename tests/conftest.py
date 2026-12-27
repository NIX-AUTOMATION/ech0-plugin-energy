"""The plugin's tests import the API 4 runtime and its harness from the repo's sdk/python (no install needed), and the
plugin's own `backend` from its folder.

The unit tests import `backend.*` once, here, and every test starts with those very modules in `sys.modules`: the
harness purges and reloads `backend` for each plugin it starts, and a unit test that patched one generation of a module
while the code looked up another would test nothing.
"""

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
SDK = Path(__file__).resolve().parents[3] / "sdk" / "python"
for folder in (SDK, PLUGIN):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

for _stale in [m for m in sys.modules if m == "backend" or m.startswith("backend.")]:
    del sys.modules[_stale]
for _name in ("adapters.keep_awake", "adapters.settings_opener", "features.keep_awake.handler",
              "features.app_poll.routes"):
    importlib.import_module("backend." + _name)
SNAPSHOT = {m: mod for m, mod in sys.modules.items() if m == "backend" or m.startswith("backend.")}


@pytest.fixture(autouse=True)
def _the_imported_backend():
    for name in [m for m in sys.modules if m == "backend" or m.startswith("backend.")]:
        del sys.modules[name]
    sys.modules.update(SNAPSHOT)
    yield

# SEAMS.md 16:41: nothing of a test shows on the person's screen (the runtime's fence, autouse).
from ech0_plugin.testing import no_desktop  # noqa: E402,F401
