"""How the system's own lists of locks are read, strictly: `systemd-inhibit --list` and the GNOME session's answers
through gdbus. Pure text in, a yes or a value out; the adapter (adapters/keep_awake.py) runs the commands."""

from __future__ import annotations

import re

# What ECH0 registers its locks under, and what is looked for in logind's list.
WHO = "ECH0"
LOGIND_WHAT = frozenset({"idle", "sleep"})
# The GNOME session's flag for «do not suspend» (gnome-session's GsmInhibitorFlag), and its names on the bus.
GNOME_SUSPEND = 4
GNOME_BUS = "org.gnome.SessionManager"
GNOME_PATH = "/org/gnome/SessionManager"

_OLD_WHO = re.compile(r"Who: (\S+) \(UID (\d+)/\S+, PID (\d+)/\S+\)")
_GNOME_LIST = re.compile(r"\(\[objectpath ((?:'[^']*')(?:, '[^']*')*)\],\)")
_GNOME_INHIBITOR = re.compile(GNOME_PATH + r"/Inhibitor\d+")


def logind_lists(listing: str, pid: int, uid: int) -> bool:
    """Whether `listing` (what `systemd-inhibit --list` printed) names the lock ECH0 asked for: held by process `pid`
    of account `uid`, under ECH0's name, against exactly idle and sleep, in the mode that blocks. Read strictly, in
    both shapes systemd prints: the table (one line per lock: WHO UID USER PID COMM WHAT WHY MODE) and, before it,
    one block of «Who / What / Why / Mode» lines per lock. Anything else is a no."""
    lines = listing.splitlines()
    for line in lines:
        cells = line.split()
        if (len(cells) >= 8 and cells[0] == WHO and cells[1] == str(uid) and cells[3] == str(pid)
                and frozenset(cells[5].split(":")) == LOGIND_WHAT and cells[-1] == "block"):
            return True
    for at, line in enumerate(lines):
        who = _OLD_WHO.fullmatch(line.strip())
        if who is None or who.group(1) != WHO or who.group(2) != str(uid) or who.group(3) != str(pid):
            continue
        rest = [each.strip() for each in lines[at + 1:at + 4]]
        if (len(rest) == 3 and rest[0].startswith("What: ") and frozenset(rest[0][6:].split(":")) == LOGIND_WHAT
                and rest[1].startswith("Why: ") and rest[2] == "Mode: block"):
            return True
    return False


def gnome_inhibitors(answer: str) -> list[str]:
    """The inhibitors' paths in gdbus' answer to the session's GetInhibitors; empty for anything that is not exactly
    that answer with exactly such paths."""
    found = _GNOME_LIST.fullmatch(answer.strip())
    if found is None:
        return []
    paths = [each[1:-1] for each in found.group(1).split(", ")]
    return paths if all(_GNOME_INHIBITOR.fullmatch(path) for path in paths) else []


def gnome_text(answer: str) -> str | None:
    """The one text in gdbus' answer («('ECH0',)»), or None."""
    found = re.fullmatch(r"\('([^']*)',\)", answer.strip())
    return found.group(1) if found else None


def gnome_number(answer: str) -> int | None:
    """The one number in gdbus' answer («(uint32 4,)»), or None."""
    found = re.fullmatch(r"\(uint32 (\d+),\)", answer.strip())
    return int(found.group(1)) if found else None
