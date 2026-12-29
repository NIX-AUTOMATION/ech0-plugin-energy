"""The switch's rules: who holds the computer awake, what `keep_awake.get` and `keep_awake.set` answer, what the
journal says, and the Mac app's helper states. The caller passes the time (`now`); nothing here reads a clock.

Who holds it (`holder`, read by the adapter): "app" (the Mac app's window and helper), "self" (this process: Windows),
"child" (a child process: Linux, a Mac installed with the line) or None (nothing on this computer can).
"""

from __future__ import annotations

SAID_ON = "mantener la computadora despierta: sí"
SAID_OFF = "mantener la computadora despierta: no"
SAID_REFUSED = "mantener la computadora despierta: esta computadora no lo permitió"

# What the app can report about the helper.
HELPER_STATES = {"ok", "falta_aprobar", "no_registrado", "error"}
# No word from the app in this time means no app (a checkout, or it hung).
NO_APP_AFTER = 30.0


def said(on: bool) -> str:
    """What the journal says when the wish is set."""
    return SAID_ON if on else SAID_OFF


def owns(who: str | None) -> bool:
    """ECH0 itself holds the computer awake (the screen draws the switch with no helper to approve)."""
    return who in ("self", "child")


def describe(awake: bool, helper: str | None, mac: bool, who: str | None) -> dict:
    """`keep_awake.get`'s answer, without `held` (which only a child holder adds)."""
    return {"awake": awake, "helper": helper, "mac": mac, "own": owns(who), "can": who is not None}


def cannot(helper: str | None) -> dict:
    """`keep_awake.set`'s answer when this computer cannot keep it awake: the wish stays off."""
    return {"awake": False, "helper": helper, "cannot": True}


def refused_before_saving(on: bool, who: str | None) -> bool:
    """Turning it on where nothing here can hold it: nothing is saved."""
    return bool(on) and who is None


def reported(state: str) -> str:
    """The helper's state as kept: an unknown state counts as an error."""
    return state if state in HELPER_STATES else "error"


def helper_now(state: str | None, at: float, now: float) -> str | None:
    """The helper's state as the app last said it at `at`, or None when the app has said nothing for NO_APP_AFTER."""
    if state is None or now - at > NO_APP_AFTER:
        return None
    return state
