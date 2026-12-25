"""Offline CLI contracts for the npm dependency-directory exclusion."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SUITE = Path(__file__).resolve().parents[1]


class NpmManifestScopeTests(unittest.TestCase):
    def run_baseline(self, root):
        # Exercise the real CLI with only synthetic local inputs and no external tools.
        env = {**os.environ, "PYTHONPATH": str(SUITE / "src"), "PATH": str(root / "no-tools")}
        proc = subprocess.run(
            [sys.executable, "-m", "seo_agent_suite", "repo-baseline", "--root", str(root), "--json"],
            cwd=SUITE, env=env, capture_output=True, text=True, check=False,
        )
        return proc.returncode, json.loads(proc.stdout)

    def test_explicit_package_roots_keep_their_own_manifests(self):
        with tempfile.TemporaryDirectory() as temp:
            for prefix in ("checkout", "node_modules/@scope"):
                with self.subTest(prefix=prefix):
                    root = Path(temp) / prefix / "demo"
                    for folder, name in ((root, "demo"), (root / "packages" / "ui", "ui")):
                        folder.mkdir(parents=True)
                        (folder / "package.json").write_text(json.dumps({"name": name, "private": True}))
                    dependency = root / "node_modules" / "transitive"
                    dependency.mkdir(parents=True)
                    (dependency / "package.json").write_text("not a manifest")
                    code, report = self.run_baseline(root)
                    self.assertEqual(code, 0)
                    self.assertEqual(report["errors"], [])
                    self.assertEqual(
                        [(item["path"], item["name"]) for item in report["manifests"]["npm"]],
                        [("package.json", "demo"), (str(Path("packages/ui/package.json")), "ui")],
                    )
                    self.assertEqual(report["registry"]["npm"], {})

    def test_invalid_explicit_package_manifest_is_not_silently_skipped(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "node_modules" / "demo"
            root.mkdir(parents=True)
            (root / "package.json").write_text("{")
            code, report = self.run_baseline(root)
            self.assertEqual(code, 1)
            self.assertEqual(report["status"], "error")
            self.assertEqual([(item["surface"], item["path"]) for item in report["errors"]],
                             [("manifest", "package.json")])

            # Auditing the whole dependency directory still excludes installed packages.
            code, report = self.run_baseline(root.parent)
            self.assertEqual(code, 0)
            self.assertEqual(report["errors"], [])
            self.assertEqual(report["manifests"]["npm"], [])


if __name__ == "__main__":
    unittest.main()
