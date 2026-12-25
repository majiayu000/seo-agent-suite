"""Offline repo-baseline CLI coverage for root license candidate evidence."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SUITE = Path(__file__).resolve().parents[1]


class RootLicensePathTests(unittest.TestCase):
    def run_cli(self, root):
        # The optional project file makes missing license evidence a blocking
        # check. No homepages, public packages, or external tools are involved.
        (root / "README.md").write_text("# Example\n", encoding="utf-8")
        project = root / "project.yaml"
        project.write_text("discoverability:\n  description: Example\n", encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-m", "seo_agent_suite", "repo-baseline", "--root",
             str(root), "--project-yaml", str(project), "--json"],
            env={**os.environ, "PATH": str(root / "no-tools"), "PYTHONPATH": str(SUITE / "src")},
            cwd=SUITE, capture_output=True, text=True, check=False,
        )
        return proc.returncode, json.loads(proc.stdout)

    def test_supported_root_names_retain_original_spelling(self):
        for name in ("LICENSE", "License.MD", "license.txt", "copying", "COPYING.MD", "Copying.txt"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / name).write_text("Synthetic candidate\n", encoding="utf-8")
                code, report = self.run_cli(root)
                self.assertEqual((code, report["status"]), (0, "ok"))
                community = report["community_files"]
                self.assertTrue(community["license"])
                self.assertEqual(community["community_file_paths"]["license"], [name])
                self.assertEqual(report["shipwise"]["checks"]["license"]["status"], "ok")
                self.assertNotIn("repo.community.license.missing", [f["id"] for f in report["findings"]])

    def test_legacy_paths_keep_their_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("COPYING", "LICENSE.md", "LICENSE"):
                (root / name).touch()
            code, report = self.run_cli(root)
            self.assertEqual(code, 0)
            self.assertEqual(report["community_files"]["community_file_paths"]["license"],
                             ["LICENSE", "LICENSE.md", "COPYING"])

    def test_nested_files_backups_and_directories_remain_out_of_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "LICENSE").mkdir()
            (root / "LICENSE.md.bak").touch()
            (root / "docs").mkdir()
            (root / "docs" / "license.txt").touch()
            code, report = self.run_cli(root)
            self.assertEqual((code, report["status"]), (1, "error"))
            self.assertFalse(report["community_files"]["license"])
            self.assertEqual(report["community_files"]["community_file_paths"]["license"], [])
            self.assertIn("repo.community.license.missing", [f["id"] for f in report["findings"]])
            self.assertEqual(report["shipwise"]["checks"]["license"]["status"], "error")


if __name__ == "__main__":
    unittest.main()
