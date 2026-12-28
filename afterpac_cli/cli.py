"""Read-only command line entry point."""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from .checks import local_checks
from .log import last_upgrade
from .releases import load_index
from .report import Report, printable
from .terminal import CREDIT, ansi, report_rows

LOG = Path("/var/log/pacman.log")
INDEX = Path(__file__).with_name("releases.json")


def terminal() -> bool:
    if not sys.stdout.isatty() or os.environ.get("TERM") == "dumb":
        return False
    try:
        "╭─→█".encode(sys.stdout.encoding or "ascii")
    except UnicodeError:
        return False
    return True


def arguments(argv: list[str], color: bool) -> argparse.Namespace:
    footer = ""
    if not {"--plain", "--json"}.intersection(argv):
        footer = ansi([("accent", ":: "), ("muted", CREDIT)]) if color else f":: {CREDIT.replace('·', '|')}"
    parser = argparse.ArgumentParser(
        prog="afterpac",
        description="Review the last completed pacman -Syu and find upstream release notes.",
        epilog=footer,
    )
    if hasattr(parser, "color"):
        parser.color = color and bool(footer)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("-i", "--interactive", "--tui", action="store_true",
                      help="browse changes, filter results and preview diffs")
    mode.add_argument("--plain", action="store_true", help="print plain text, as in a pipe")
    mode.add_argument("--json", action="store_true", help="write one JSON object to stdout")
    parser.add_argument("--checks", action=argparse.BooleanOptionalAction,
                        help="include or skip checks for config files, services, kernel modules, broken links and orphans")
    parser.add_argument("--log", type=Path, default=LOG, metavar="PATH",
                        help=f"read a pacman log (default: {LOG})")
    parser.add_argument("--releases", type=Path, default=INDEX, metavar="PATH", help="use a local release index")
    parser.add_argument("--sources", action="store_true", help="list upstream sources without reading the log")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    tty = terminal()
    color = tty and "NO_COLOR" not in os.environ
    args = arguments(argv if argv is not None else sys.argv[1:], color)
    interactive = args.interactive and tty and sys.stdin.isatty()
    styled = color and not (args.plain or args.json) and (not args.interactive or interactive)
    try:
        index = load_index(args.releases)
    except (OSError, ValueError) as exc:
        print(f"afterpac: could not read release index {printable(str(args.releases))} ({printable(str(exc))})", file=sys.stderr)
        return 1

    report = Report(index)
    if not args.sources:
        try:
            with args.log.open(encoding="utf-8", errors="replace") as log:
                report.upgrade = last_upgrade(log)
        except OSError as exc:
            print(f"afterpac: could not read {printable(str(args.log))} ({printable(str(exc))})", file=sys.stderr)
            return 1
        if not report.upgrade:
            print(f"afterpac: no completed system upgrade in {printable(str(args.log))}", file=sys.stderr)
            return 1
        automatic = args.log == LOG and (styled or interactive or args.json)
        if args.checks or (args.checks is None and automatic):
            report.checks = local_checks()

    if args.json:
        print(json.dumps(report.as_json()))
        return 0
    if interactive:
        try:
            import curses

            from .navigator import browse
        except ImportError:
            print("afterpac: curses is unavailable. Printing the report.", file=sys.stderr)
        else:
            try:
                curses.wrapper(browse, report, color)
                return 0
            except KeyboardInterrupt:
                return 130
            except curses.error:
                print("afterpac: cannot open the navigator. Printing the report.", file=sys.stderr)

    columns = shutil.get_terminal_size().columns
    if styled and columns >= 32:
        extended = "256" in os.environ.get("TERM", "") or bool(os.environ.get("COLORTERM"))
        for row in report_rows(report, min(120, columns)):
            print(ansi(row, extended))
    else:
        for line in report.plain():
            print(line)
    return 0
