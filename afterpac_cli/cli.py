"""Read-only command line entry point."""

import argparse
from pathlib import Path
import sys

from .log import last_upgrade
from .releases import load_index, match_notes


def printable(value: str | None) -> str:
    if value is None:
        return "none"
    return "".join(char if char.isprintable() else "?" for char in value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="afterpac",
        description="Show the last completed pacman system upgrade and link to upstream release notes.",
    )
    parser.add_argument("--log", type=Path, default=Path("/var/log/pacman.log"), help="pacman log to read")
    parser.add_argument("--releases", type=Path, default=Path(__file__).with_name("releases.json"), help="local release index to read")
    parser.add_argument("--sources", action="store_true", help="list curated sources without reading the log")
    args = parser.parse_args(argv)

    try:
        index = load_index(args.releases)
    except (OSError, ValueError) as exc:
        print(f"afterpac: could not read release index {printable(str(args.releases))} ({printable(str(exc))})", file=sys.stderr)
        return 1
    if args.sources:
        print(f"{len(index.packages)} upstream sources indexed on {index.as_of}\n")
        for name, source in sorted(index.packages.items()):
            print(f"{name:<15} {source.url}")
            if source.issue:
                print(f"{'':<15} Coverage gap. {source.issue}")
        return 0

    try:
        with args.log.open(encoding="utf-8", errors="replace") as log:
            upgrade = last_upgrade(log)
    except OSError as exc:
        print(f"afterpac: could not read {printable(str(args.log))} ({printable(str(exc))})", file=sys.stderr)
        return 1
    if not upgrade:
        print(f"afterpac: no completed system upgrade in {printable(str(args.log))}", file=sys.stderr)
        return 1

    print(f"System upgrade completed at {printable(upgrade.completed)}")
    count = len(upgrade.changes)
    print(f"{count} package {'change' if count == 1 else 'changes'}. Upstream index dated {index.as_of}.")
    skipped = upgrade.later_incomplete
    if skipped:
        print(f"Skipped {skipped} later incomplete system upgrade {'transaction' if skipped == 1 else 'transactions'}.")
    if upgrade.unreadable:
        print(f"Coverage gap. {upgrade.unreadable} package change {'line could' if upgrade.unreadable == 1 else 'lines could'} not be read.")

    for change in upgrade.changes:
        action = f"  [{change.action}]" if change.action != "upgraded" else ""
        print(f"\n{change.package}  {printable(change.old)} -> {printable(change.new)}{action}")
        source = index.packages.get(change.package)
        coverage = match_notes(change, source)
        if coverage.explanation:
            print(f"  {coverage.explanation}")
        for release in coverage.matches:
            print(f"  {release.version}  {release.url}")
        for gap in coverage.gaps:
            print(f"  Coverage gap. {gap}")
        if source:
            print(f"  Source  {source.url}")
    return 0
