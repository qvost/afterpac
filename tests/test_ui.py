import io
import json
import os
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from afterpac_cli.checks import Finding
from afterpac_cli.cli import main
from afterpac_cli.log import Change, Upgrade, last_upgrade
from afterpac_cli.navigator import Navigator, screen
from afterpac_cli.releases import load_index
from afterpac_cli.report import Report
from afterpac_cli.terminal import ansi, report_rows, width

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"
LOG = FIXTURES / "pacman.log"
INDEX = FIXTURES / "releases.json"
ARGS = ["--log", str(LOG), "--releases", str(INDEX)]


class Terminal(io.StringIO):
    encoding = "utf-8"

    def isatty(self):
        return True


def render(*options, no_color=False, columns=90):
    env = {"TERM": "xterm-256color", "COLUMNS": str(columns)}
    if no_color:
        env["NO_COLOR"] = "1"
    with patch.dict(os.environ, env, clear=True), redirect_stdout(Terminal()) as out:
        assert main(ARGS + list(options)) == 0
    return out.getvalue()


class OutputTests(unittest.TestCase):
    def cli(self, *options):
        return subprocess.run([ROOT / "afterpac", *options], capture_output=True, text=True,
                              timeout=5, check=False)

    def test_redirect_no_color_and_plain_keep_the_same_report(self):
        plain = render("--plain")
        self.assertIn("bat  0.25.0-1 -> 0.26.0-1", plain)
        self.assertNotIn("Siddid", plain)
        self.assertNotIn("\033", plain)
        self.assertEqual(plain, render(no_color=True))
        self.assertEqual(plain, self.cli(*ARGS).stdout)
        self.assertEqual(plain, self.cli(*ARGS, "--interactive").stdout)

    def test_tty_summary_and_footer(self):
        output = render()
        for expected in ("\033[", "╭", "█", "3 release notes", "1 coverage gap", "Siddid Pandey",
                         "github.com/qvost/afterpac", "11:12:07", "Skipped 2", "bat/releases/tag/v0.26.0"):
            self.assertIn(expected, output)
        self.assertNotIn("On this machine", output)
        self.assertIn("Siddid Pandey", self.cli("--help").stdout)
        self.assertNotIn("Siddid", self.cli("--plain", "--help").stdout)
        self.assertNotIn("Siddid", self.cli("--json", "--help").stdout)

    def test_json_preserves_transaction_coverage_and_null_versions(self):
        output = render("--json")
        self.assertNotIn("Siddid", output)
        self.assertNotIn("\033", output)
        data = json.loads(output)
        self.assertEqual(data["later_incomplete"], 2)
        self.assertEqual(data["index_date"], "2026-12-24")
        self.assertIsNone(data["checks"])
        self.assertEqual(data["changes"][0]["releases"][0]["version"], "0.26.0")
        self.assertTrue(data["changes"][3]["gaps"])
        self.assertIsNone(data["changes"][4]["old"])
        self.assertIsNone(data["changes"][5]["new"])

    def test_local_checks_and_source_isolation(self):
        finding = Finding("Kernel", "ok", "6.10", "Modules found.")
        with patch("afterpac_cli.cli.local_checks", return_value=[finding]) as checks:
            self.assertIn("On this machine", render("--plain", "--checks"))
            self.assertEqual(json.loads(render("--json", "--checks"))["checks"][0]["status"], "ok")
            with patch("afterpac_cli.cli.LOG", LOG):
                self.assertIn("On this machine", render())
                self.assertNotIn("On this machine", render("--no-checks"))
                self.assertNotIn("On this machine", render("--plain"))
            sources = json.loads(render("--sources", "--json", "--checks", "--log", "missing"))
            self.assertEqual(len(sources["sources"]), 3)
            self.assertEqual(checks.call_count, 3)

    def test_errors_keep_stderr_and_exit_codes(self):
        for options in (["--log", "missing"], ["--log", str(INDEX)], ["--releases", str(LOG)]):
            result = self.cli(*options, "--json")
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            self.assertIn("afterpac:", result.stderr)
        self.assertEqual(self.cli("--json", "--plain").returncode, 2)

    def test_width_and_control_characters(self):
        change = Change("upgraded", "very-long-name" * 4, "1.0-1", "2.0-1\x1b[2J")
        index = load_index(INDEX)
        upgrade = Upgrade("start", "bad\033timestamp", [change], unreadable=2)
        check = Finding("Links", "broken", "/etc/" + "界" * 40, "target\tbroken")
        for report in (Report(index, upgrade, [check]), Report(index, Upgrade("start")), Report(index)):
            for columns in (32, 40, 64, 80, 120):
                for row in report_rows(report, columns):
                    self.assertLessEqual(width(row), columns, row)
                    self.assertNotIn("\x1b[2J", ansi(row))
                    self.assertNotIn("\t", ansi(row))


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.report = Report(load_index(INDEX), last_upgrade(LOG.read_text().splitlines()))
        self.nav = Navigator(self.report)

    def press(self, *keys):
        for key in keys:
            _, page, limit = screen(self.nav, 100, 20)
            self.nav.key(key, page, limit)

    def test_filter_navigation_and_empty_result(self):
        self.press("down", "j", "k")
        self.assertEqual(self.nav.selected.title, "tmux")
        self.press("tab", "/", "M", "E", "enter", "enter")
        self.assertEqual(self.nav.selected.title, "mesa")
        self.assertTrue(self.nav.inspecting)
        self.assertIn("mesa3d", self.nav.key("y", 5, 0))
        self.press("escape", "right")
        self.assertIsNone(self.nav.selected)
        self.press("enter", "escape")
        self.assertFalse(self.nav.inspecting)
        self.assertEqual(self.nav.selected.title, "unlisted-tool")
        self.press("backtab", "left", "end")
        self.assertEqual(self.nav.selected.title, "old-tool")

    def test_check_tabs_preview_only_on_enter_and_clamped_scrolling(self):
        self.report.checks = [Finding("Config", "pacnew", "/etc/test.pacnew", "Compare files.", "diff -u a b")]
        self.nav = Navigator(self.report)
        self.assertTrue({"Config", "Services", "Kernel", "Links", "Orphans", "Packages"} <= set(self.nav.tabs))
        with patch("afterpac_cli.navigator.config_diff", return_value=["+setting"] * 20) as diff:
            self.press("tab", "j", "k")
            diff.assert_not_called()
            self.assertEqual(self.nav.key("y", 5, 0), "diff -u a b")
            self.press("enter", "pgdn", "end")
            diff.assert_called_once_with(Path("/etc/test.pacnew"))
            self.assertGreater(self.nav.offset, 0)
            rows, _, _ = screen(self.nav, 80, 50)
            self.assertEqual(self.nav.offset, 0)
            self.assertIn("+setting", str(rows))
            self.press("escape", "tab")
            self.assertFalse(self.nav.diff)
            self.assertIsNone(self.nav.selected)

    def test_layout_fits_small_and_wide_terminals(self):
        self.report.checks = [Finding("Config", "pacnew", "界" * 80, "")]
        for report in (self.report, Report(self.report.index)):
            nav = Navigator(report)
            for columns, height in ((24, 7), (34, 11), (70, 18), (100, 20), (130, 32)):
                for key in ("?", "escape", "down", "enter", "escape", "/", "x", "escape"):
                    rows, page, limit = screen(nav, columns, height)
                    self.assertEqual(len(rows), height)
                    for row in rows:
                        self.assertLessEqual(width(row), columns, row)
                    nav.key(key, page, limit)
