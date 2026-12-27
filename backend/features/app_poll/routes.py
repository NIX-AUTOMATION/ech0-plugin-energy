"""Energy's own routes, `/energia*` (moved from the core's capabilities/mac/routes.py), which Entrada forwards.

- `GET /energia/app?helper=<state>`: the Mac app's poll, every 3 s, with the secret it handed ECH0 at start
  (`X-ECH0-Shutdown`, the value of `ECH0_SHUTDOWN_TOKEN`, which the launcher put in the base's environment and the base
  passed on). It says how the helper is and takes what the person wants. The secret is the proof, compared in constant
  time: without it, with another, or with no secret set here (a checkout, the installed editions) the answer is 403
  (SEAMS.md, 14:00 A14). Never through the tunnel, and only for a loopback Host.
- `GET /energia`, `POST /energia {"awake"}`, `POST /energia/ajustes`: the panel's old routes, the owner's (Entrada's
  gate `owner`). Who asks is read only through the shared check `ech0_plugin.platform.door` (audit A09/A30: the
  `ECH0-Caller` must prove the principal door, SEAMS.md 14:28), and must be the owner. The two writes change what the
  person chose, so they need the person's click too (SEAMS.md 14:33); opening the settings is only from this computer.
"""

from __future__ import annotations

import hmac
import json
import os
import sys
from collections.abc import Callable
from typing import Any

from ech0_plugin.platform import door
from ech0_plugin.server import Request, Response

from ..keep_awake.handler import SAID_OFF, SAID_ON

SHUTDOWN_HEADER = "x-ech0-shutdown"
TOKEN_VARIABLE = "ECH0_SHUTDOWN_TOKEN"
LOOPBACK = ("127.0.0.1", "localhost", "[::1]", "::1")
NOT_THERE = {"error": "no existe esa ruta"}
REFUSED = {"error": "not allowed"}
SIGN_IN = {"error": "sign in required"}
# Entrada's own words for a write that is not the person's click (nix-tunnel domain/policy.py NOT_FROM_PANEL).
NOT_A_CLICK = {"error": "Lo que este plugin cambia sale solo de la página de ECH0 en esta computadora",
               "problem": "not_from_panel"}


def _json(status: int, body: Any) -> Response:
    return status, {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}, json.dumps(body)


def _loopback_host(value: str | None) -> bool:
    if not value:
        return True
    host = value.strip().lower()
    if host.startswith("["):
        host = host[: host.find("]") + 1] if "]" in host else host
    else:
        host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return host in LOOPBACK


def _from_this_computer(requester: dict) -> bool:
    return requester.get("via") in ("panel", "local") and not requester.get("off_computer")


class Routes:
    def __init__(self, ctx: Any, keep_awake: Any, token: Callable[[], str] | None = None) -> None:
        """`keep_awake`: features/keep_awake/handler.py's KeepAwake; `token`: the Mac app's secret, read once at start
        from the environment the base passed on."""
        self.ctx = ctx
        self.ka = keep_awake
        secret = os.environ.get(TOKEN_VARIABLE, "") if token is None else None
        self.token = token if token is not None else (lambda: secret)

    def __call__(self, request: Request) -> Response:
        path = request.path.rstrip("/") or "/"
        if path == "/energia/app":
            return self._app(request)
        requester = door.requester(self.ctx, request.headers)
        if requester is None or requester.get("who") != "owner":
            return _json(401, SIGN_IN)
        if path == "/energia" and request.method == "GET":
            return _json(200, {"awake": self.ka.sleep.read_setting(self.ka.path), "helper": self.ka.sleep.ayudante(),
                               "mac": sys.platform == "darwin"})
        if path == "/energia" and request.method == "POST":
            if requester.get("click") is not True:
                return _json(403, NOT_A_CLICK)
            try:
                value = (request.json() or {}).get("awake")
            except (ValueError, AttributeError):
                value = None
            if not isinstance(value, bool):
                return _json(400, {"error": "awake tiene que ser true o false"})
            self.ka.sleep.save_setting(self.ka.path, value, self.ka.edition())
            self.ka.journal.append("panel", SAID_ON if value else SAID_OFF)
            return _json(200, {"awake": value, "helper": self.ka.sleep.ayudante()})
        if path == "/energia/ajustes" and request.method == "POST":
            if not _from_this_computer(requester):
                return _json(404, NOT_THERE)
            if requester.get("click") is not True:
                return _json(403, NOT_A_CLICK)
            return _json(200, self.ka.open_settings())
        return _json(404, NOT_THERE)

    def _app(self, request: Request) -> Response:
        expected = self.token()
        given = request.header(SHUTDOWN_HEADER, "") or ""
        if request.method != "GET" or not expected or not _loopback_host(request.header("host")):
            return _json(403, REFUSED)
        if not hmac.compare_digest(given.encode("utf-8", "surrogateescape"), expected.encode("utf-8", "surrogateescape")):
            return _json(403, REFUSED)
        if request.header(door.CALLER_HEADER) is not None:
            # Forwarded: only by the principal door (the shared check), and never for a request from outside this
            # computer.
            requester = door.requester(self.ctx, request.headers)
            if requester is None or requester.get("via") == "tunnel" or requester.get("off_computer"):
                return _json(403, REFUSED)
        state = (request.query.get("helper") or [""])[0]
        if state:
            self.ka.sleep.reportar(state)
        return _json(200, {"awake": self.ka.sleep.read_setting(self.ka.path)})
