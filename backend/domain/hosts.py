"""Which Host header names this computer (the Mac app's poll is only answered for one)."""

from __future__ import annotations

LOOPBACK = ("127.0.0.1", "localhost", "[::1]", "::1")


def loopback_host(value: str | None) -> bool:
    if not value:
        return True
    host = value.strip().lower()
    if host.startswith("["):
        host = host[: host.find("]") + 1] if "]" in host else host
    else:
        host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return host in LOOPBACK
