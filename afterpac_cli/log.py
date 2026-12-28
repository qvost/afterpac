"""Scan pacman's log in file order, keeping only the current and last complete upgrade."""

from collections.abc import Iterable
from dataclasses import dataclass, field
import re
import shlex


@dataclass(frozen=True)
class Change:
    action: str
    package: str
    old: str | None
    new: str | None


@dataclass
class Upgrade:
    started: str
    completed: str = ""
    changes: list[Change] = field(default_factory=list)
    unreadable: int = 0
    later_incomplete: int = 0


LINE = re.compile(r"^\[([^\]]+)\] \[(PACMAN|ALPM)\] (.*)$")
CHANGE = re.compile(
    r"(upgraded|downgraded|installed|removed|reinstalled) ([\w@.+-]+) "
    r"\(([^\s()]+)(?: -> ([^\s()]+))?\)", re.ASCII
)


def system_command(message: str) -> bool:
    # A log excerpt may have the invocation but omit the full upgrade marker.
    try:
        args = shlex.split(message.removeprefix("Running ").strip("'"))[1:]
    except ValueError:
        return False
    if "--" in args:
        args = args[:args.index("--")]
    flags = "".join(arg[1:] for arg in args if re.fullmatch(r"-[A-Za-z]+", arg))
    return ("S" in flags or "--sync" in args) and ("u" in flags or "--sysupgrade" in args)


def parse_change(message: str) -> Change | None:
    match = CHANGE.fullmatch(message)
    if not match:
        return None
    action, package, before, after = match.groups()
    if action in ("upgraded", "downgraded"):
        return Change(action, package, before, after) if after else None
    if after:
        return None
    old = None if action == "installed" else before
    new = None if action == "removed" else before
    return Change(action, package, old, new)


def last_upgrade(lines: Iterable[str]) -> Upgrade | None:
    last = current = None
    pending = False
    for line in lines:
        match = LINE.fullmatch(line.rstrip("\r\n"))
        if not match:
            continue
        stamp, source, message = match.groups()
        if source == "PACMAN":
            if message.startswith("Running ") or message == "starting full system upgrade":
                if current and last:
                    last.later_incomplete += 1
                current = None
                pending = message == "starting full system upgrade" or system_command(message)
            continue

        if message == "transaction started":
            if current and last:
                last.later_incomplete += 1
            current = Upgrade(stamp) if pending else None
            pending = False
        elif message == "transaction completed":
            if current:
                current.completed = stamp
                last = current
            current = None
            pending = False
        elif message.startswith(("transaction interrupted", "transaction failed", "transaction aborted")):
            if current and last:
                last.later_incomplete += 1
            current = None
            pending = False
        elif current:
            change = parse_change(message)
            if change:
                current.changes.append(change)
            elif message.startswith(("upgraded ", "downgraded ", "installed ", "removed ", "reinstalled ")):
                current.unreadable += 1
    if current and last:
        last.later_incomplete += 1
    return last
