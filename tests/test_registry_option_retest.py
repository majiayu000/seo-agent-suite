"""Offline CLI retests must not silently omit a rejected package selector."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


SRC = Path(__file__).resolve().parents[1] / "src"


class RegistryOptionRetestTests(unittest.TestCase):
    def audit(self, root, *args):
        result = subprocess.run(
            [sys.executable, "-m", "seo_agent_suite", *args], cwd=root,
            env={**os.environ, "PATH": "", "PYTHONPATH": str(SRC)},
            capture_output=True, text=True, timeout=10,
        )
        return result.returncode, json.loads(result.stdout)

    def test_rejected_explicit_name_does_not_offer_a_clean_unrelated_retest(self):
        with tempfile.TemporaryDirectory() as root:
            for flag in ("--npm", "--crate"):
                with self.subTest(flag=flag):
                    args = ("repo-baseline", "--root", root, "--max-input-bytes", "0", "--json")
                    code, rejected = self.audit(root, *args, flag, "bad name")
                    self.assertEqual(code, 1)
                    self.assertEqual(rejected["errors"][0]["path"], flag)
                    finding = next(f for f in rejected["findings"] if f["id"] == "repo.manifest." + flag)
                    action = finding["action"]
                    self.assertNotIn("retest", action)
                    self.assertIn(flag, action["summary"])
                    self.assertNotIn("bad name", json.dumps(rejected))
                    # Dropping the selector is precisely the false success to avoid.
                    code, omitted = self.audit(root, *args)
                    self.assertEqual((code, omitted["errors"]), (0, []))

    def test_manifest_name_retest_still_reproduces_the_error(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, "package.json").write_text('{"name":"bad name"}', encoding="utf-8")
            code, first = self.audit(root, "repo-baseline", "--root", root,
                                     "--max-input-bytes", "100", "--json")
            self.assertEqual(code, 1)
            row = next(f for f in first["findings"] if f["id"] == "repo.manifest.package.json")
            command, *args = shlex.split(row["action"]["retest"])
            self.assertEqual(command, "seo-agent")
            code, replay = self.audit(root, *args)
            self.assertEqual((code, replay["errors"]), (1, first["errors"]))
            self.assertEqual(replay["max_input_bytes"], 100)


if __name__ == "__main__":
    unittest.main()
