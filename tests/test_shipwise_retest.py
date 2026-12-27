"""Replay the Shipwise finding against the selected record, even outside the repo."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


SRC = Path(__file__).resolve().parents[1] / "src"


def audit(root, args):
    process = subprocess.run(
        [sys.executable, "-m", "seo_agent_suite", *args], cwd=root,
        env={**os.environ, "PATH": "", "PYTHONPATH": str(SRC)},
        capture_output=True, text=True, timeout=10,
    )
    return process.returncode, json.loads(process.stdout)


class ShipwiseRetestTests(unittest.TestCase):
    def test_retest_keeps_checking_the_record_until_the_field_is_fixed(self):
        for dirname in ("repo", "repo with spaces"):
            with self.subTest(dirname=dirname), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp, dirname)
                root.mkdir()
                (root / "README.md").write_text("# Demo\n", encoding="utf-8")
                (root / "LICENSE").touch()
                record = Path(tmp, "release team's plan.yaml")
                record.write_text("discoverability:\n  topics:\n    - INVALID\n", encoding="utf-8")
                code, first = audit(root, ["repo", "--root", str(root), "--project-yaml", str(record), "--json"])
                self.assertEqual(code, 1)
                error_id = "repo.shipwise.topics_format"
                row = next(item for item in first["findings"] if item["id"] == error_id)
                command, *args = shlex.split(row["action"]["retest"])
                self.assertEqual(command, "seo-agent")
                code, replay = audit(root, args)
                self.assertEqual(code, 1)
                self.assertEqual(replay["errors"], first["errors"])
                self.assertEqual(replay["shipwise"]["project_yaml"], str(record.resolve()))

                record.write_text("discoverability:\n  topics:\n    - valid-topic\n", encoding="utf-8")
                code, repaired = audit(root, args)
                self.assertEqual(code, 0)
                self.assertEqual(repaired["shipwise"]["project_yaml"], str(record.resolve()))
                self.assertEqual(repaired["shipwise"]["checks"]["topics_format"]["status"], "ok")

    def test_record_size_failure_does_not_suggest_an_unbounded_retest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            record = root / "release.yaml"
            record.write_text("discoverability: {}\n", encoding="utf-8")
            code, report = audit(root, ["repo-baseline", "--root", tmp, "--project-yaml",
                                       str(record), "--max-input-bytes", "0", "--json"])
            self.assertEqual(code, 1)
            row = next(f for f in report["findings"] if f["surface"] == "shipwise")
            self.assertEqual(row["evidence"][0]["value"]["reason_code"], "input_too_large")
            self.assertNotIn("retest", row["action"])
            self.assertIn("--max-input-bytes", row["action"]["summary"])


if __name__ == "__main__":
    unittest.main()
