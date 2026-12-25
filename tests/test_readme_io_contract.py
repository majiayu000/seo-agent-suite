"""An observed README with an unreadable body is not a missing README."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli
from seo_agent_suite.paths import load_script


class ReadmeReadErrorTests(unittest.TestCase):
    def run_baseline(self, root, *options):
        output = io.StringIO()
        with patch.dict(os.environ, {"PATH": ""}), contextlib.redirect_stdout(output):
            code = cli.main(["repo-baseline", "--root", str(root), "--json", *options])
        return code, json.loads(output.getvalue())

    def test_unreadable_candidate_is_a_read_error_and_siblings_survive(self):
        collector = load_script("repo_seo_baseline.py")
        original_read = collector.read_input_text
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            unreadable = root / "README.md"
            unreadable.write_text("# Not collected\n", encoding="utf-8")

            def fail_one_read(path, *args, **kwargs):
                if path == unreadable:
                    raise PermissionError("synthetic read failure")
                return original_read(path, *args, **kwargs)

            for sibling in (False, True):
                if sibling:
                    (root / "docs").mkdir()
                    (root / "docs" / "README.md").write_text("# Available\n", encoding="utf-8")
                for options in ((), ("--max-input-bytes", "64")):
                    with self.subTest(sibling=sibling, options=options):
                        with patch.object(collector, "read_input_text", side_effect=fail_one_read):
                            code, report = self.run_baseline(root, *options)
                        self.assertEqual((code, report["status"]), (1, "error"))
                        rows = {row["path"]: row for row in report["readmes"]}
                        failed = rows["README.md"]
                        self.assertEqual(set(failed), {"path", "status", "reason", "reason_code"})
                        self.assertEqual((failed["status"], failed["reason_code"]), ("error", "read_error"))
                        self.assertEqual(report["errors"], [{"surface": "readme", **failed}])
                        community = report["community_files"]
                        self.assertTrue(community["readme"])
                        self.assertCountEqual(community["community_file_paths"]["readme"], rows)
                        ids = {row["id"] for row in report["findings"]}
                        self.assertNotIn("repo.readme.missing", ids)
                        self.assertNotIn("repo.community.readme.missing", ids)
                        if sibling:
                            self.assertEqual(rows[str(Path("docs") / "README.md")]["first_heading"], "# Available")

    def test_absent_candidate_still_reports_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, report = self.run_baseline(Path(tmp))
        self.assertEqual(code, 0)
        self.assertEqual(report["readmes"], [])
        self.assertFalse(report["community_files"]["readme"])
        self.assertEqual(report["errors"], [])
        self.assertIn("repo.readme.missing", {row["id"] for row in report["findings"]})


if __name__ == "__main__":
    unittest.main()
