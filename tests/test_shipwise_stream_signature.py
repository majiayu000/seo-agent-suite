"""A UTF-8 signature is stream metadata, not part of the first Shipwise key."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BOM = b"\xef\xbb\xbf"


class ShipwiseBomTests(unittest.TestCase):
    def audit(self, root, data, limit=None):
        record = root / "project.yaml"
        record.write_bytes(data)
        return subprocess.run(
            [sys.executable, "-m", "seo_agent_suite", "repo-baseline",
             "--root", str(root), "--project-yaml", str(record), "--json",
             *(["--max-input-bytes", str(limit)] if limit is not None else [])],
            cwd=root, env={**os.environ, "PATH": "", "PYTHONPATH": str(ROOT / "src")},
            text=True, capture_output=True, timeout=10,
        )

    def test_initial_signature_is_ignored_but_literal_character_and_raw_budget_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").touch()
            (root / "LICENSE").touch()
            for eol in (b"\n", b"\r\n"):
                text = eol.join((b"discoverability:", '  description: "Before\ufeffAfter"'.encode(), b""))
                for raw in (text, BOM + text):
                    for limit in (None, len(raw)):
                        with self.subTest(eol=eol, signature=raw.startswith(BOM), limit=limit):
                            result = self.audit(root, raw, limit)
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertEqual(json.loads(result.stdout)["shipwise"]["discoverability"],
                                             {"description": "Before\ufeffAfter"})
                bounded = self.audit(root, BOM + text, len(BOM + text) - 1)
                self.assertEqual(bounded.returncode, 1, bounded.stderr)
                self.assertEqual(json.loads(bounded.stdout)["shipwise"]["reason_code"], "input_too_large")

    def test_initial_signature_cannot_hide_a_duplicate_declaration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = BOM + b"discoverability:\n  description: First\ndiscoverability:\n  description: Second\n"
            for limit in (None, len(raw)):
                with self.subTest(limit=limit):
                    result = self.audit(root, raw, limit)
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("duplicate top-level discoverability key at line 3", result.stderr)


if __name__ == "__main__":
    unittest.main()
