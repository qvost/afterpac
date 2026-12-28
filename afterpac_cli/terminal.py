"""Terminal cells and styles shared by the scrolling report and the navigator."""

import unicodedata
from collections import Counter
from collections.abc import Iterator
from datetime import datetime

from .report import Package, Report, count, printable

BYLINE = "by qvost"
CREDIT = f"{BYLINE}  ·  github.com/qvost/afterpac"
Row = list[tuple[str, str]]
# xterm palette index, basic terminal fallback
COLORS = {
    "accent": (81, 6), "good": (79, 2), "warn": (215, 3), "bad": (204, 1),
    "violet": (147, 5), "muted": (248, 7), "edge": (60, 4),
}
ACTIONS = {
    "upgraded": ("accent", "↑"), "installed": ("good", "+"), "removed": ("bad", "−"),
    "downgraded": ("warn", "↓"), "reinstalled": ("violet", "="),
}
STATUS = {
    "restart": "warn", "reboot": "bad", "broken": "bad", "ok": "good",
    "pacnew": "warn", "pacsave": "warn", "orphan": "violet", "partial": "muted", "unknown": "warn", "gap": "warn",
}


def cells(text: str) -> int:
    if text.isascii():
        return len(text)
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1
               for c in text)


def width(row: Row) -> int:
    return sum(cells(text) for _, text in row)


def take(text: str, size: int) -> str:
    if size < 1:
        return ""
    if text.isascii():
        return text[:size]
    for i, char in enumerate(text):
        size -= cells(char)
        if size < 0:
            return text[:i]
    return text


def clip(text: str, size: int) -> str:
    if cells(text) <= size:
        return text
    return take(text, size - 1) + "…" if size > 0 else ""


def wrap(text: str, size: int) -> Iterator[str]:
    """Wrap at spaces where possible, and keep long paths and URLs intact across rows."""
    size = max(size, 2)
    while text:
        part = take(text, size)
        if len(part) != len(text) and not text[len(part)].isspace():
            split = part.rfind(" ")
            if split > 0 and (split > size // 3 or text[split + 1:].startswith("https://")):
                part = part[:split]
        yield part
        text = text[len(part):].lstrip(" ")


def sides(left: Row, right: Row, size: int) -> Row:
    if not right:
        return left
    space = size - width(left) - width(right)
    return left + [("", " " * space)] + right if space > 0 else left


def ansi(row: Row, extended: bool = True) -> str:
    parts = []
    for style, text in row:
        color = style.removeprefix("badge-")
        if color in COLORS:
            index, basic = COLORS[color]
            if style == color:
                code = f"38;5;{index}" if extended else str(30 + basic)
            else:
                code = f"1;38;5;17;48;5;{index}" if extended else f"1;30;{40 + basic}"
        elif style == "bold":
            code = "1"
        elif style == "active":
            code = "1;38;5;17;48;5;81" if extended else "1;30;46"
        else:
            parts.append(text)
            continue
        parts.append(f"\033[{code}m{text}\033[0m")
    return "".join(parts)


def _pack(rows: list[Row], values: Row, size: int) -> None:
    """Keep each count next to its label when the summary wraps."""
    for style, text in values:
        if width(rows[-1]) + cells(text) + 3 > size:
            rows.append([])
        if rows[-1]:
            rows[-1].append(("", "   "))
        rows[-1].append((style, text))


def _summary(report: Report, size: int) -> list[Row]:
    if not report.upgrade:
        releases = sum(len(s.releases) for s in report.index.packages.values())
        values = [("bold", count(len(report.index.packages), "source")), ("muted", count(releases, "release"))]
        rows = [[]]
        _pack(rows, values, size)
        return rows
    actions = Counter(p.change.action for p in report.packages)
    total = len(report.packages)
    notes = sum(len(p.coverage.matches) for p in report.packages)
    gaps = sum(len(p.coverage.gaps) for p in report.packages)
    title = [("bold", count(total, "change"))]
    legend = [(color, f"{actions[action]} {action}") for action, (color, _) in ACTIONS.items() if actions[action]]
    legend_size = width(legend) + 3 * len(legend)
    length = min(24, size - width(title) - 3 - legend_size)
    if length < 8:
        length = min(24, size - width(title) - 3)
    if total and length >= len(legend):
        title.append(("", "   "))
        # Keep even a single removal visible in a large upgrade.
        remaining = len(legend)
        used = filled = 0
        for action, (color, _) in ACTIONS.items():
            if actions[action]:
                used += actions[action]
                remaining -= 1
                end = min(length - remaining, max(filled + 1, round(used / total * length)))
                title.append((color, "█" * (end - filled)))
                filled = end
    rows = [title]
    _pack(rows, legend, size)
    coverage = [("good" if notes else "muted", count(notes, "release note")),
                ("warn" if gaps else "muted", count(gaps, "coverage gap"))]
    rows.append([])
    _pack(rows, coverage, size)
    date = [("muted", f"Index {report.index.as_of}")]
    if size >= width(rows[-1]) + width(date) + 2:
        rows[-1] = sides(rows[-1], date, size)
    elif size >= width(rows[0]) + width(date) + 2:
        rows[0] = sides(rows[0], date, size)
    else:
        rows.append(date)
    if report.checks is not None:
        checks = Counter(item.status for item in report.checks)
        review = sum(checks[k] for k in ("pacnew", "pacsave", "restart", "reboot", "broken"))
        system = [("warn" if review else "muted", f"{review} to review")]
        if checks["orphan"]:
            system.append(("violet", count(checks["orphan"], "orphan")))
        if checks["reboot"]:
            system.append(("bad", "Reboot recommended"))
        elif checks["ok"]:
            system.append(("good", "Kernel modules present"))
        if checks["partial"] or checks["unknown"]:
            system.append(("muted", "Partial scan"))
        rows.append([])
        _pack(rows, system, size)
    return rows


def header(report: Report, size: int, compact: bool = False) -> list[Row]:
    brand = [("active", " :: afterpac ")]
    if report.upgrade:
        stamp = printable(report.upgrade.completed)
        try:
            stamp = datetime.fromisoformat(stamp).strftime("%Y-%m-%d  %H:%M:%S %z").strip()
        except ValueError:
            pass
        label = "pacman -Syu"
    else:
        stamp, label = str(report.index.as_of), "Upstream sources"
    if size >= 60:
        brand.append(("bold", "  " + label))
    available = size - width(brand) - 1
    if len(stamp) > available and "  " in stamp:
        stamp = stamp.split("  ", 1)[0]
    line = sides(brand, [("muted", clip(stamp, available))], size)
    if compact or size < 32:
        return [line]
    rows = [line, [("edge", "╭" + "─" * (size - 2) + "╮")]]
    for row in _summary(report, size - 6):
        rows.append([("edge", "│  "), *row, ("edge", " " * (size - 4 - width(row)) + "│")])
    rows.append([("edge", "╰" + "─" * (size - 2) + "╯")])
    for warning in report.warnings:
        for i, part in enumerate(wrap(warning, size - 5)):
            badge = ("badge-warn", " ! ") if not i else ("", "   ")
            rows.append([badge, ("warn", "  " + part)])
    return rows


def delta(package: Package) -> str:
    change = package.change
    if change.old == change.new or not change.old or not change.new:
        return printable(change.new or change.old)
    return f"{printable(change.old)} → {printable(change.new)}"


def package_notes(package: Package) -> Iterator[tuple[str, str, str]]:
    coverage = package.coverage
    for release in coverage.matches:
        yield "good", release.version, release.url or ""
    if coverage.explanation:
        yield "muted", "", coverage.explanation
    for gap in coverage.gaps:
        yield "warn", "Coverage gap.", gap
    if package.source:
        yield "muted", "Source", package.source.url


def _indented(style: str, value: str, size: int) -> Iterator[Row]:
    for part in wrap(printable(value), size - 4):
        yield [("edge", "  │ "), (style, part)]


def _packages(report: Report, size: int) -> Iterator[Row]:
    longest = max((len(p.change.package) for p in report.packages), default=0)
    for package in report.packages:
        change = package.change
        color, symbol = ACTIONS[change.action]
        label = [(color, f"{symbol}  "), ("bold", change.package)]
        version = delta(package)
        padding = min(longest, size // 3) - len(change.package) + 3
        left = label + [("", " " * max(2, padding)), ("", version)]
        if width(left) + len(change.action) + 2 <= size:
            yield sides(left, [(color, change.action)], size)
        else:
            yield from ([(color, part)] for part in wrap(f"{symbol}  {change.package}  {change.action}", size))
            yield from _indented("", version, size)
        for style, label, text in package_notes(package):
            value = f"{label}  {text}" if label else text
            yield from _indented(style, value, size)


def report_rows(report: Report, size: int) -> Iterator[Row]:
    yield from header(report, size)
    if report.upgrade:
        if report.checks is not None:
            yield []
            yield [("bold", "On this machine")]
            orphans = [f.title for f in report.checks if f.status == "orphan"]
            shown = set()
            for item in report.checks:
                if item.status == "orphan" or (item.title, item.detail) in shown:
                    continue
                shown.add((item.title, item.detail))
                title = printable(item.title)
                if item.category == "Kernel":
                    title = "Kernel " + title
                for i, part in enumerate(wrap(title, size - 12)):
                    badge = (f"badge-{STATUS[item.status]}", f" {item.status:^7} ") if not i else ("", " " * 9)
                    yield [badge, ("bold", "   " + part)]
                for part in wrap(printable(item.detail), size - 12):
                    yield [("muted", " " * 12 + part)]
            if orphans:
                for i, part in enumerate(wrap("  ".join(orphans), size - 12)):
                    yield [("badge-violet", " orphans ") if not i else ("", " " * 9), ("", "   " + part)]
        if report.packages:
            yield []
            yield [("bold", "Package changes")]
            yield from _packages(report, size)
    else:
        for name, source in sorted(report.index.packages.items()):
            left = f"{name:<16}"
            if len(left) + len(source.url) < size:
                yield [("bold", left + " "), ("accent", source.url)]
            else:
                yield from ([("bold", part)] for part in wrap(name, size))
                yield from _indented("accent", source.url, size)
            if source.issue:
                yield from _indented("warn", f"Coverage gap. {source.issue}", size)
    yield []
    hint = "afterpac -i" if report.upgrade else "afterpac -i --sources"
    for i, part in enumerate(wrap(CREDIT, size - 3)):
        right = [("accent", hint)] if not i else []
        yield sides([("accent", ":: ") if not i else ("", "   "), ("muted", part)], right, size)
