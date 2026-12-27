"""Generated repo retests keep the evidence record and per-file admission limit."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


SRC = Path(__file__).resolve().parents[1] / "src"


sys.path.insert(0, str(SRC))
from seo_agent_suite.report import findings_from_repo_baseline


def audit(root, args):
    process = subprocess.run(
        [sys.executable, "-m", "seo_agent_suite", *args], cwd=root,
        env={**os.environ, "PATH": "", "PYTHONPATH": str(SRC)},
        capture_output=True, text=True, timeout=10,
    )
    return process.returncode, json.loads(process.stdout)


class RepoRetestTests(unittest.TestCase):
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
                self.assertNotIn("--max-input-bytes", args)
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
            command, *args = shlex.split(row["action"]["retest"])
            self.assertEqual(command, "seo-agent")
            self.assertEqual(args[args.index("--max-input-bytes") + 1], "0")
            code, replay = audit(root, args)
            self.assertEqual((code, replay["errors"]), (1, report["errors"]))

    def test_manifest_and_readme_retests_keep_a_positive_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, "repo with spaces")
            root.mkdir()
            files = {"README.md": "# Demo", "package.json": "{}", "Cargo.toml": "# cargo",
                     "pyproject.toml": "# python"}
            for filename, text in files.items():
                (root / filename).write_text(text + " " * 9, encoding="utf-8")
            code, first = audit(root, ["repo", "--root", str(root), "--max-input-bytes", "8", "--json"])
            self.assertEqual(code, 1)
            self.assertEqual(first["max_input_bytes"], 8)
            self.assertCountEqual([e["path"] for e in first["errors"]], files)
            rows = [f for f in first["findings"] if f["surface"] in {"readme", "manifest"}]
            self.assertEqual(len(rows), len(files))
            commands = {f["action"]["retest"] for f in rows}
            self.assertEqual(len(commands), 1)
            command, *args = shlex.split(commands.pop())
            self.assertEqual(command, "seo-agent")
            code, replay = audit(root, args)
            self.assertEqual((code, replay["errors"]), (1, first["errors"]))
            for filename, text in files.items():
                (root / filename).write_text(text, encoding="utf-8")
            code, repaired = audit(root, args)
            self.assertEqual((code, repaired["errors"]), (0, []))

    def test_unrecorded_or_invalid_limits_cannot_produce_unbounded_retests(self):
        for extra in ({}, {"max_input_bytes": False}, {"max_input_bytes": -1}, {"max_input_bytes": "8"}):
            with self.subTest(extra=extra):
                evidence = {"root": "/fixture", "errors": [{"surface": "readme", "path": "README.md",
                            "reason_code": "input_too_large"}], **extra}
                row = findings_from_repo_baseline(evidence)[0]
                self.assertNotIn("retest", row["action"])
                self.assertIn("--max-input-bytes", row["action"]["summary"])


if __name__ == "__main__":
    unittest.main()
