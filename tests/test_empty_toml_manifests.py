"""Repository audits distinguish a parsed empty TOML document from no file."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class TomlManifestPresenceTests(unittest.TestCase):
    def audit(self, contents):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for filename, data in contents.items():
                (root / filename).write_bytes(data)
            proc = subprocess.run(
                [sys.executable, "-m", "seo_agent_suite", "repo-baseline",
                 "--root", tmp, "--json"],
                cwd=tmp, env={**os.environ, "PATH": ""}, capture_output=True,
                text=True, timeout=10,
            )
            self.assertEqual(proc.stderr, "")
            return proc.returncode, json.loads(proc.stdout)

    def test_empty_toml_retains_path_not_package_identity(self):
        for content in (b"", b"  \n\t\n", b"# no metadata yet\n"):
            with self.subTest(content=content):
                code, report = self.audit({"Cargo.toml": content, "pyproject.toml": content})
                self.assertEqual(code, 0)
                self.assertEqual(report["errors"], [])
                for key, filename in (("cargo", "Cargo.toml"), ("python", "pyproject.toml")):
                    entry = report["manifests"][key]
                    self.assertIsInstance(entry, dict)
                    self.assertEqual(entry["path"], filename)
                    self.assertIsNone(entry["name"])
                    self.assertIsNone(entry["description"])
                self.assertEqual(report["registry"], {"crates": {}, "npm": {}})

    def test_absent_files_stay_absent(self):
        code, report = self.audit({})
        self.assertEqual(code, 0)
        self.assertIsNone(report["manifests"]["cargo"])
        self.assertIsNone(report["manifests"]["python"])

    def test_malformed_toml_still_emits_file_errors(self):
        code, report = self.audit({"Cargo.toml": b"[", "pyproject.toml": b"["})
        self.assertEqual(code, 1)
        self.assertEqual({row["path"] for row in report["errors"]}, {"Cargo.toml", "pyproject.toml"})
        for key in ("cargo", "python"):
            self.assertEqual(report["manifests"][key]["status"], "error")


if __name__ == "__main__":
    unittest.main()
