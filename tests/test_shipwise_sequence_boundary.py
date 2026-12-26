"""A completed inline Shipwise value cannot own later block sequence items."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class ShipwiseSequenceBoundaryTests(unittest.TestCase):
    def run_record(self, fields, *options):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Fixture\n", encoding="utf-8")
            (root / "LICENSE").touch()
            record = root / "project.yaml"
            record.write_text("discoverability:\n" + fields, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-m", "seo_agent_suite", "repo-baseline", "--root", tmp,
                 "--project-yaml", str(record), "--json", *options],
                cwd=root, env={**os.environ, "PATH": "",
                               "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
                capture_output=True, text=True, timeout=10,
            )

    def test_inline_empty_sequence_cannot_consume_block_items(self):
        for options in ((), ("--max-input-bytes", "512")):
            for field, suffix in (("keywords", ""), ("topics", " # already closed")):
                with self.subTest(options=options, field=field):
                    result = self.run_record(f"  {field}: []{suffix}\n    - unexpected-item\n", *options)
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("list item without list key", result.stderr)
                    self.assertNotIn("unexpected-item", result.stderr)

    def test_inline_empty_and_ordinary_block_sequences_remain_supported(self):
        result = self.run_record("  topics: [] # no topics\n  keywords: # block list\n"
                                 "    - first\n    - second\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["shipwise"]["discoverability"],
                         {"topics": [], "keywords": ["first", "second"]})


if __name__ == "__main__":
    unittest.main()
