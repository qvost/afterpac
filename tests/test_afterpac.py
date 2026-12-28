from pathlib import Path
import subprocess
import unittest

from afterpac_cli.log import Change, last_upgrade
from afterpac_cli.refresh import SOURCES, listing
from afterpac_cli.releases import arch_key, load_index, match_notes

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


class UpgradeLogTests(unittest.TestCase):
    def test_returns_last_completed_upgrade_and_skips_later_interrupted_or_open_transactions(self):
        with (FIXTURES / "pacman.log").open(encoding="utf-8") as file:
            upgrade = last_upgrade(file)
        self.assertIsNotNone(upgrade)
        assert upgrade is not None
        self.assertEqual(upgrade.completed, "2026-12-20T11:12:07+0545")
        self.assertEqual(
            [change.package for change in upgrade.changes],
            ["bat", "tmux", "mesa", "unlisted-tool", "sample-tool", "old-tool"],
        )
        self.assertEqual(upgrade.later_incomplete, 2)

    def test_ignores_non_system_sync_transaction(self):
        upgrade = last_upgrade([
            "[x] [PACMAN] Running 'pacman -S package'\n",
            "[x] [ALPM] transaction started\n",
            "[x] [ALPM] upgraded pkg (1.0-1 -> 2.0-1)\n",
            "[x] [ALPM] transaction completed\n",
        ])
        self.assertIsNone(upgrade)


class ReleaseIndexTests(unittest.TestCase):
    def test_bundled_index_covers_the_curated_sources(self):
        index = load_index(ROOT / "afterpac_cli" / "releases.json")
        self.assertEqual(len(index.packages), 30)
        self.assertEqual({name: source.url for name, source in index.packages.items()}, SOURCES)
        for name, source in index.packages.items():
            self.assertTrue(source.releases or source.issue, name)

    def test_openssh_listing_uses_explicit_portable_versions_for_shared_notes(self):
        body = """
        <a href='txt/release-10.6p2' id='10.6p2'>OpenSSH 10.6p2</a>
        <a href='txt/release-10.6' id='10.6'>OpenSSH 10.6</a>/<a href='txt/release-10.6' id='10.6p1'>10.6p1</a>
        <a href='txt/release-10.5' id='10.5'>OpenSSH 10.5</a>
        """
        self.assertEqual(listing("openssh", SOURCES["openssh"], body), {
            "10.6p1": "https://www.openssh.com/txt/release-10.6",
            "10.6p2": "https://www.openssh.com/txt/release-10.6p2",
        })


class ReleaseMatchingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = load_index(FIXTURES / "releases.json")

    def test_arch_epoch_and_pkgrel_do_not_distort_upstream_range(self):
        self.assertEqual(arch_key("mesa", "1:25.0.0-4.2"), arch_key("mesa", "25.0.0-1"))
        self.assertEqual(arch_key("linux", "7.3.4.arch1-2"), arch_key("linux", "7.3.4.arch1-1"))
        self.assertLess(arch_key("tmux", "3.7a-1"), arch_key("tmux", "3.7b-1"))

    def test_matches_releases_in_open_closed_range_and_keeps_explicit_gaps(self):
        coverage = match_notes(Change("upgraded", "bat", "0.25.0-1", "0.27.0-1"), self.index.packages["bat"])
        self.assertEqual([release.version for release in coverage.matches], ["0.26.0", "0.27.0"])
        self.assertFalse(coverage.gaps)

        partial = match_notes(Change("upgraded", "bat", "0.24.0-1", "0.27.0-1"), self.index.packages["bat"])
        self.assertTrue(any("previous upstream version" in gap for gap in partial.gaps))

    def test_new_removed_and_downgraded_changes_are_not_given_release_notes(self):
        source = self.index.packages["bat"]
        self.assertIn("New install", match_notes(Change("installed", "bat", None, "0.27.0-1"), source).explanation or "")
        self.assertIn("Removed", match_notes(Change("removed", "bat", "0.27.0-1", None), source).explanation or "")
        self.assertIn("No forward", match_notes(Change("downgraded", "bat", "0.27.0-1", "0.26.0-1"), source).explanation or "")

    def test_cli_uses_only_fixture_paths_and_displays_interruption_and_notes(self):
        result = subprocess.run(
            [ROOT / "afterpac", "--log", FIXTURES / "pacman.log", "--releases", FIXTURES / "releases.json"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Skipped 2 later incomplete system upgrade transactions.", result.stdout)
        self.assertIn("bat  0.25.0-1 -> 0.26.0-1", result.stdout)
        self.assertIn("https://github.com/sharkdp/bat/releases/tag/v0.26.0", result.stdout)
        self.assertNotIn("0.27.0", result.stdout)
        self.assertIn(
            "unlisted-tool  1.0-1 -> 1.1-1\n  Coverage gap. No curated upstream source for this package.",
            result.stdout,
        )

    def test_arch_rebuild_is_upstream_unchanged(self):
        coverage = match_notes(Change("upgraded", "bat", "0.26.0-1", "0.26.0-2"), self.index.packages["bat"])
        self.assertEqual(coverage.explanation, "Upstream version unchanged.")

    def test_release_without_a_note_link_is_reported_as_a_gap(self):
        from afterpac_cli.releases import Release, Source

        source = Source("https://example.org/releases", (
            Release("0.25.0", arch_key("bat", "0.25.0-1"), "https://example.org/0.25.0"),
            Release("0.26.0", arch_key("bat", "0.26.0-1"), None),
        ))
        coverage = match_notes(Change("upgraded", "bat", "0.25.0-1", "0.26.0-1"), source)
        self.assertFalse(coverage.matches)
        self.assertTrue(any("No release notes indexed" in gap for gap in coverage.gaps))


if __name__ == "__main__":
    unittest.main()
