"""Keyboard navigation over a single read-only report."""

import base64
import curses
import sys
from dataclasses import dataclass
from pathlib import Path

from .checks import config_diff
from .report import Report, count, printable
from .terminal import (
    ACTIONS,
    BYLINE,
    COLORS,
    CREDIT,
    STATUS,
    Row,
    cells,
    clip,
    delta,
    header,
    package_notes,
    sides,
    take,
    width,
    wrap,
)


@dataclass(frozen=True)
class Item:
    title: str
    status: str
    summary: str
    details: list[tuple[str, str, str]]
    copy: str | None = None
    config: Path | None = None


def categories(report: Report) -> dict[str, list[Item]]:
    if not report.upgrade:
        sources = []
        for name, source in sorted(report.index.packages.items()):
            notes = [("accent", "Source", source.url)]
            if source.issue:
                notes.append(("warn", "Coverage gap.", source.issue))
            notes.extend(("good" if r.url else "muted", r.version, r.url or "No notes")
                         for r in reversed(source.releases))
            sources.append(Item(name, "gap" if source.issue else "source", count(len(source.releases), "release"),
                                notes, source.url))
        return {"Sources": sources, "Issues": [s for s in sources if s.status == "gap"]}

    packages = []
    notes = []
    gaps = []
    for package in report.packages:
        change = package.change
        target = package.source.url if package.source else None
        if package.coverage.matches:
            target = package.coverage.matches[-1].url
        item = Item(change.package, change.action, delta(package), list(package_notes(package)), target)
        packages.append(item)
        if package.coverage.matches:
            notes.append(item)
        if package.coverage.gaps:
            gaps.append(item)
    if report.checks is None:
        return {"Packages": packages, "Notes": notes, "Gaps": gaps}

    groups: dict[str, list[Item]] = {name: [] for name in ("Config", "Services", "Kernel", "Links", "Orphans")}
    attention, others = [], []
    for finding in report.checks:
        config = Path(finding.title) if finding.status in ("pacnew", "pacsave") else None
        details = [("", "", printable(finding.detail))]
        if finding.command:
            details.append(("accent", "Command preview", finding.command))
        item = Item(printable(finding.title), finding.status, finding.category, details, finding.command, config)
        groups[finding.category].append(item)
        if item.status in ("reboot", "restart", "broken", "pacnew", "pacsave"):
            attention.append(item)
        elif item.status != "partial" or not any(i.title == item.title for i in others):
            others.append(item)
    return {"All": attention + packages + others, **groups, "Packages": packages, "Gaps": gaps}


class Navigator:
    def __init__(self, report: Report):
        self.report = report
        self.groups = categories(report)
        self.tabs = list(self.groups)
        self.tab = self.position = self.offset = 0
        self.searching = self.inspecting = self.help = False
        self.query = self.message = ""
        self.diff: list[str] = []
        self.visible = self.groups[self.tabs[0]]

    @property
    def selected(self) -> Item | None:
        return self.visible[self.position] if self.visible else None

    def filter(self, query: str) -> None:
        self.query = query
        group = self.groups[self.tabs[self.tab]]
        find = query.casefold()
        self.visible = [item for item in group if find in f"{item.title} {item.status} {item.summary}".casefold()]
        self.position = self.offset = 0

    def key(self, key: str, page: int, limit: int) -> str | None:
        """Return a clipboard payload only for a direct copy request."""
        self.message = ""
        if self.searching:
            if key in ("escape", "enter"):
                self.searching = False
                if key == "escape":
                    self.filter("")
            elif key == "backspace":
                self.filter(self.query[:-1])
            elif len(key) == 1 and key.isprintable():
                self.filter(self.query + key)
            return None
        if key == "?":
            self.help = not self.help
            self.offset = 0
        elif key in ("escape", "backspace"):
            if self.help:
                self.help = False
            elif self.inspecting:
                self.inspecting = False
                self.diff = []
            elif self.query:
                self.filter("")
            self.offset = 0
        elif key in ("up", "k", "down", "j", "pgup", "pgdn", "home", "end", "g", "G"):
            step = {"up": -1, "k": -1, "down": 1, "j": 1, "pgup": -page, "pgdn": page,
                    "home": -limit, "g": -limit, "end": limit, "G": limit}[key]
            if self.inspecting or self.help:
                self.offset = max(0, min(limit, self.offset + step))
            else:
                self.position = max(0, min(limit, self.position + step))
        elif self.help:
            return None
        elif key in ("tab", "right", "backtab", "left"):
            self.tab = (self.tab + (1 if key in ("tab", "right") else -1)) % len(self.tabs)
            self.inspecting = False
            self.diff = []
            self.filter(self.query)
        elif key == "/" and not self.inspecting:
            self.searching = True
        elif key == "enter" and self.selected:
            if not self.inspecting and self.selected.config:
                self.diff = config_diff(self.selected.config)
            self.inspecting = not self.inspecting
            if not self.inspecting:
                self.diff = []
            self.offset = 0
        elif key == "y" and self.selected:
            self.message = "Sent to terminal clipboard" if self.selected.copy else "No command or URL to copy"
            return self.selected.copy
        return None


HELP = [
    "↑ ↓   j k        Move or scroll",
    "← →   Tab        Switch categories",
    "Shift+Tab        Previous category",
    "PgUp  PgDn       Move one page",
    "Home  End        Jump to the first or last row",
    "/                Filter by name, version or status",
    "Enter            Inspect a result or close it",
    "Esc              Go back or clear a filter",
    "y                Copy a command or the latest matching URL",
    "?                Toggle this help",
    "q                Quit",
    "",
    "Enter reads config files for a diff. Commands are previews only.",
    "Copy uses OSC 52. Your terminal may block clipboard access.",
]


def tabs(nav: Navigator, size: int) -> Row:
    row = []
    for i, (name, items) in enumerate(nav.groups.items()):
        if i:
            row.append(("", " "))
        row.append(("active" if i == nav.tab else "", f" {name} {len(items)} "))
    if width(row) <= size:
        return row
    compact = [("active", text) if style == "active" else ("", text.split()[0] if text.strip() else "  ")
               for style, text in row]
    if width(compact) <= size:
        return compact
    current = row[nav.tab * 2]
    return sides([current], [("muted", f"←  {nav.tab + 1}/{len(nav.tabs)}  →")], size)


def details(item: Item, size: int, diff: list[str]) -> list[Row]:
    color = ACTIONS[item.status][0] if item.status in ACTIONS else STATUS.get(item.status, "accent")
    rows: list[Row] = [[("bold", part)] for part in wrap(item.title, size)]
    rows.append([(color, item.status), ("muted", "   " + item.summary)])
    if width(rows[-1]) > size:
        rows[-1] = [(color, item.status)]
        rows.extend([("muted", part)] for part in wrap(item.summary, size))
    for style, label, text in item.details:
        rows.append([])
        if label:
            if style == "good":
                label = f"Release notes for {label}"
            rows.extend([("muted", part)] for part in wrap(label, size))
        rows.extend([(style, part)] for part in wrap(text, size))
    if item.config and not diff:
        rows.extend([[], [("warn", "Enter to compare files")]])
    if diff:
        rows.append([])
        for line in diff:
            color = "good" if line.startswith("+") else "bad" if line.startswith("-") else ""
            if line.startswith("@@"):
                color = "violet"
            if line:
                rows.extend([(color, part)] for part in wrap(printable(line), size))
            else:
                rows.append([])
    return rows


def list_row(item: Item, size: int, selected: bool) -> Row:
    if item.status in ACTIONS:
        color, marker = ACTIONS[item.status]
        info = item.summary
    else:
        color = STATUS.get(item.status, "accent")
        marker = "!" if color in ("bad", "warn") else "·"
        info = item.summary if item.status == "source" else item.status
    if cells(info) + 18 > size:
        info = item.status
    title = clip(item.title, size - cells(info) - 8)
    left = [(color, f"  {marker} "), ("", title)]
    row = sides(left, [(color if item.status in STATUS else "muted", info + "  ")], size)
    if selected:
        return [("selected", "›" + "".join(text for _, text in row)[1:])]
    return row


def screen(nav: Navigator, size: int, height: int) -> tuple[list[Row], int, int]:
    """Lay out the current frame and return its page size and last scroll position."""
    if size < 24 or height < 7:
        return [[("warn", "Resize or press q")]], 1, 0
    top = header(nav.report, size, compact=height < 16 or nav.inspecting or nav.help)
    if nav.help:
        top.append([("bold", "Keyboard shortcuts")])
    else:
        if len(top) > height - 8:
            top = top[:1]
        if height >= 20:
            top.append([])
        top.append(tabs(nav, size))
        if nav.query or nav.searching:
            top.append([("accent", "/ "), ("", clip(nav.query, size - 4)), ("accent", "▌" if nav.searching else "")])
    if height >= 17:
        top.append([])
    footer_gap = int(height >= 18)
    page = max(1, height - len(top) - 2 - footer_gap)
    item = nav.selected
    if nav.help or nav.inspecting and item:
        data = [[("", part)] for line in HELP for part in wrap(line, size)] if nav.help else details(item, size, nav.diff)
        limit = max(0, len(data) - page)
        nav.offset = min(nav.offset, limit)
        body = data[nav.offset:nav.offset + page]
        position = f"{nav.offset + 1}/{limit + 1}" if limit else ""
        keys = "↑↓ scroll   Esc back   ? help   q quit" if nav.help else "↑↓ scroll   Esc back   y copy   ? help   q quit"
    else:
        limit = max(0, len(nav.visible) - 1)
        start = max(0, min(nav.position - page // 2, len(nav.visible) - page))
        split = size >= 94 and item is not None
        left = max(41, size * 43 // 100) if split else size
        body = [list_row(entry, left, start + i == nav.position)
                for i, entry in enumerate(nav.visible[start:start + page])]
        if not item:
            text = "No matches. Esc clears the filter." if nav.query else "No results in this category."
            body = [[("muted", part)] for part in wrap(text, size)]
        if split:
            preview = details(item, size - left - 5, [])
            if len(preview) > page:
                preview[page - 1] = [("accent", "Enter for more")]
            body.extend([] for _ in range(page - len(body)))
            for i, row in enumerate(body):
                row += [("", " " * (left - width(row))), ("edge", "  │  ")]
                if i < len(preview):
                    row.extend(preview[i])
        position = f"{nav.position + 1 if item else 0}/{len(nav.visible)}"
        keys = "↑↓ move   Tab category   / filter   Enter inspect   y copy   ? help   q quit"
        if nav.searching:
            keys = "Enter apply   Esc cancel"
    if cells(keys) > size and not (nav.inspecting or nav.help or nav.searching):
        keys = "Tab category   / filter   Enter inspect   ? help   q quit"
    if cells(keys) > size:
        keys = "Esc back   ? help   q quit" if nav.inspecting or nav.help else "Tab   /   Enter   ?   q quit"
    if cells(keys) > size:
        keys = "? help   q quit"
    credit = CREDIT if len(CREDIT) + len(position) + 4 <= size else BYLINE
    footer = [("accent", ":: "), ("muted", credit)]
    commands = []
    for hint in keys.split("   "):
        key, _, label = hint.partition(" ")
        if commands:
            commands.append(("", "   "))
        commands.append(("accent", key))
        if label:
            commands.append(("", " " + label))
    if nav.message:
        commands = [("accent", clip(nav.message, size))]
    bottom = [[]] * footer_gap + [commands, sides(footer, [("muted", position)], size)]
    return top + body[:page] + [[] for _ in range(page - len(body))] + bottom, page, limit


KEYS = {
    curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_LEFT: "left", curses.KEY_RIGHT: "right",
    curses.KEY_HOME: "home", curses.KEY_END: "end", curses.KEY_PPAGE: "pgup", curses.KEY_NPAGE: "pgdn",
    curses.KEY_BTAB: "backtab", curses.KEY_BACKSPACE: "backspace", curses.KEY_ENTER: "enter",
    "\x1b": "escape", "\t": "tab", "\n": "enter", "\r": "enter", "\x7f": "backspace", "\b": "backspace",
}


def palette(color: bool) -> dict[str, int]:
    attrs = {"bold": curses.A_BOLD, "active": curses.A_REVERSE | curses.A_BOLD}
    if color and curses.has_colors():
        curses.use_default_colors()
        for pair, (style, (index, basic)) in enumerate(COLORS.items(), 1):
            curses.init_pair(pair, index if curses.COLORS >= 256 else basic, -1)
            attrs[style] = curses.color_pair(pair)
            attrs[f"badge-{style}"] = curses.A_BOLD | curses.A_REVERSE | attrs[style]
        attrs["active"] |= attrs["accent"]
    attrs["selected"] = attrs["active"]
    if color and curses.has_colors() and curses.COLORS >= 256:
        selection = len(COLORS) + 1
        curses.init_pair(selection, 159, 24)
        attrs["selected"] = curses.color_pair(selection) | curses.A_BOLD
    return attrs


def read_key(window: curses.window) -> str:
    raw = window.get_wch()
    # Some terminals send normal cursor sequences even in application mode.
    if raw == "\x1b":
        window.nodelay(True)
        try:
            next_key = window.get_wch()
            if next_key in ("[", "O"):
                code = window.get_wch()
                return {"A": "up", "B": "down", "C": "right", "D": "left"}.get(code, "escape")
            if isinstance(next_key, str):
                curses.unget_wch(next_key)
            else:
                curses.ungetch(next_key)
        except curses.error:
            pass
        finally:
            window.nodelay(False)
    return KEYS.get(raw, raw if isinstance(raw, str) else "")


def browse(window: curses.window, report: Report, color: bool) -> None:
    nav = Navigator(report)
    attrs = palette(color)
    curses.set_escdelay(40)
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    while True:
        height, columns = window.getmaxyx()
        margin = 2 if columns >= 60 else 1
        size = max(1, columns - margin * 2)
        rows, page, limit = screen(nav, size, height)
        window.erase()
        for y, row in enumerate(rows[:height]):
            x = margin
            for style, text in row:
                text = take(text, columns - margin - x)
                if text:
                    window.addstr(y, x, text, attrs.get(style, 0))
                    x += cells(text)
        window.refresh()
        key = read_key(window)
        if key == "q" and not nav.searching:
            return
        if not key:
            continue
        copy = nav.key(key, page, limit)
        if copy:
            payload = base64.b64encode(copy.encode()).decode("ascii")
            sys.stdout.write(f"\033]52;c;{payload}\a")
            sys.stdout.flush()
