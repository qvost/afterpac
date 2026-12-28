import os
import shlex
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from afterpac_cli.checks import (
    config_diff,
    file_checks,
    kernel_check,
    orphan_checks,
    service_checks,
)


class LocalChecks(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.etc = self.root / "etc"
        self.bin = self.root / "bin"
        self.etc.mkdir()
        self.bin.mkdir()

    def test_config_diff_direction_and_quoted_command(self):
        active = self.etc / "a file's.conf"
        active.write_text("current\n")
        new = active.with_suffix(".conf.pacnew")
        saved = active.with_suffix(".conf.pacsave")
        new.write_text("default\n")
        saved.write_text("previous\n")
        with patch("afterpac_cli.checks._read_config", side_effect=AssertionError):
            findings = file_checks(self.etc, self.bin)
        self.assertEqual([f.status for f in findings], ["pacnew", "pacsave"])
        self.assertEqual(shlex.split(findings[0].command), ["diff", "-u", "--", str(active), str(new)])
        self.assertEqual(config_diff(new)[-2:], ["-current", "+default"])
        self.assertEqual(config_diff(saved)[-2:], ["-previous", "+current"])
        self.assertEqual(active.read_text(), "current\n")
        new.write_text("current")
        self.assertIn(r"\ No newline at end of file", config_diff(new))

    def test_preview_skips_missing_symlink_binary_large_and_special_files(self):
        new = self.etc / "test.pacnew"
        new.write_text("hello")
        active = self.etc / "test"
        self.assertIn("Cannot compare", config_diff(new)[0])
        active.symlink_to(new)
        self.assertIn("Cannot compare", config_diff(new)[0])
        active.unlink()
        active.write_bytes(b"\0")
        self.assertIn("binary", config_diff(new)[0])
        active.write_bytes(b"x" * 65537)
        self.assertIn("limit", config_diff(new)[0])
        active.unlink()
        os.mkfifo(active)
        self.assertIn("regular file", config_diff(new)[0])

    def test_broken_links_and_untrusted_paths(self):
        (self.bin / "bad link").symlink_to("missing")
        (self.bin / "ok").symlink_to(self.etc)
        (self.etc / "line\nbreak.pacnew").touch()
        checks = file_checks(self.etc, self.bin)
        self.assertEqual([f.status for f in checks], ["pacnew", "broken"])
        self.assertIsNone(checks[0].command)
        partial = file_checks(self.root / "missing", self.bin)
        self.assertEqual({f.category for f in partial if f.status == "partial"}, {"Config", "Links"})

    def test_kernel_modules_distinguish_missing_install_and_build_directory(self):
        (self.root / "old/build").mkdir(parents=True)
        self.assertEqual(kernel_check(self.root, "old").status, "unknown")
        (self.root / "new/kernel").mkdir(parents=True)
        self.assertEqual(kernel_check(self.root, "new").status, "ok")
        self.assertEqual(kernel_check(self.root, "old").status, "reboot")

    def test_deleted_code_in_services_only_and_no_duplicate_units(self):
        groups = ["system.slice/example.service", "system.slice/example.service",
                  f"user.slice/user-{os.getuid()}.slice/user@{os.getuid()}.service/app.slice/app.service", "system.slice/other.scope"]
        for i, group in enumerate(groups, 1):
            proc = self.root / str(i)
            proc.mkdir()
            (proc / "cgroup").write_text(f"0::/{group}\n")
            (proc / "maps").write_text(
                "1-2 r-xp 000 01:02 1 /usr/lib/libtest.so (deleted)\n"
                "2-3 r--p 000 01:02 2 /usr/share/cache (deleted)\n"
                "3-4 r-xp 000 01:02 3 /usr/bin/current\n"
            )
        findings = service_checks(self.root)
        self.assertEqual([f.command for f in findings], [
            "systemctl restart -- example.service", "systemctl --user restart -- app.service",
        ])
        self.assertNotIn("cache", findings[0].detail)
        self.assertEqual(service_checks(self.bin)[0].status, "unknown")

    @patch("afterpac_cli.checks.subprocess.run")
    def test_pacman_query_empty_errors_and_orphans(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "a\nb\n", "")
        self.assertEqual([f.title for f in orphan_checks()], ["a", "b"])
        self.assertEqual(run.call_args.args[0], ["pacman", "-Qdtq"])
        run.return_value = subprocess.CompletedProcess([], 1, "", "")
        self.assertEqual(orphan_checks(), [])
        run.return_value = subprocess.CompletedProcess([], 1, "", "cannot read database")
        self.assertEqual(orphan_checks()[0].status, "unknown")
        run.side_effect = FileNotFoundError()
        self.assertEqual(orphan_checks()[0].status, "unknown")
