"""README-prefixed image assets are not textual README candidates."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SRC = Path(__file__).resolve().parents[1] / "src"


class ReadmeImageAssetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for directory in (self.root / ".github", self.root / "docs"):
            directory.mkdir()
        (self.root / "LICENSE").touch()
        self.record = self.root / "project.yaml"
        self.record.write_text("discoverability:\n  description: Fixture\n", encoding="utf-8")
        (self.root / "README-banner.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg"><text>Demo cover</text></svg>', encoding="utf-8")
        (self.root / ".github" / "README.md.PNG").write_bytes(b"\x89PNG\r\n\x1a\n")
        (self.root / "docs" / "readme-preview.WeBp").write_bytes(b"RIFF\x00\x00\x00\x00WEBP")

    def baseline(self, *args):
        run = subprocess.run(
            [sys.executable, "-m", "seo_agent_suite", "repo-baseline",
             "--root", str(self.root), "--json", *args], cwd=self.root,
            env={**os.environ, "PATH": "", "PYTHONPATH": str(SRC)}, text=True,
            capture_output=True, check=False, timeout=15)
        return run.returncode, json.loads(run.stdout)

    def test_asset_only_project_fails_required_shipwise_readme(self):
        code, report = self.baseline("--project-yaml", str(self.record))
        self.assertEqual((code, report["status"]), (1, "error"))
        self.assertEqual(report["readmes"], [])
        self.assertFalse(report["community_files"]["readme"])
        self.assertEqual(report["community_files"]["community_file_paths"]["readme"], [])
        self.assertEqual(report["shipwise"]["checks"]["readme"]["status"], "error")
        self.assertEqual([(e["surface"], e["check"]) for e in report["errors"]], [("shipwise", "readme")])
        self.assertIn("repo.readme.missing", [f["id"] for f in report["findings"]])

    def test_assets_do_not_create_read_errors_or_suppress_missing_finding(self):
        code, report = self.baseline("--max-input-bytes", "0")
        self.assertEqual((code, report["errors"]), (0, []))
        self.assertEqual(report["readmes"], [])
        self.assertIn("repo.community.readme.missing", [f["id"] for f in report["findings"]])

    def test_localized_and_extensionless_documents_keep_original_paths(self):
        paths = [Path(".github") / "README", Path("README.zh-CN.md"), Path("docs") / "ReadMe.rst"]
        for path in paths:
            (self.root / path).write_text("# Reference\n", encoding="utf-8")
        code, report = self.baseline("--project-yaml", str(self.record))
        self.assertEqual((code, report["errors"]), (0, []))
        actual = [r["path"] for r in report["readmes"]]
        self.assertEqual(actual, [str(p) for p in sorted(paths)])
        self.assertEqual(actual, report["community_files"]["community_file_paths"]["readme"])
        self.assertEqual(report["community_files"], report["shipwise"]["community_files"])
        self.assertEqual(report["shipwise"]["checks"]["readme"]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
