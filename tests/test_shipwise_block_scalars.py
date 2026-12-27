"""A block-scalar header in a Shipwise record is not keyword or description text."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class ShipwiseBlockScalarTests(unittest.TestCase):
    def run_record(self, fields, *options):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Example\n", encoding="utf-8")
            (root / "LICENSE").touch()
            record = root / "project.yaml"
            record.write_text("discoverability:\n" + fields, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-m", "seo_agent_suite", "repo-baseline", "--root", tmp,
                 "--project-yaml", str(record), "--json", *options], cwd=root,
                env={**os.environ, "PATH": "", "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
                capture_output=True, text=True, timeout=10,
            )

    def test_literal_and_folded_headers_are_not_evidence(self):
        for fields in ("  description: |\n", "  primary_keyword: >- # label\n",
                       "  keywords:\n    - |2+\n", "  keywords:\n    - !!str >+2\n",
                       "  description: |\n    first line of private fixture text\n"):
            for options in ((), ("--max-input-bytes", "512")):
                with self.subTest(fields=fields, options=options):
                    result = self.run_record(fields, *options)
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("unsupported YAML block scalar", result.stderr)
                    self.assertNotIn("private fixture text", result.stderr)

    def test_quoted_markers_and_mid_string_punctuation_are_text(self):
        result = self.run_record("  description: '|'\n  primary_keyword: a > b\n"
                                 '  keywords:\n    - ">-"\n    - docs | guide\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        block = json.loads(result.stdout)["shipwise"]["discoverability"]
        self.assertEqual(block, {"description": "|", "primary_keyword": "a > b",
                                 "keywords": [">-", "docs | guide"]})


if __name__ == "__main__":
    unittest.main()
