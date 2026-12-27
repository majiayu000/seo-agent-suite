"""The package CLI must preserve explicit registry selectors as single values."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class RegistryArgumentForwardingTests(unittest.TestCase):
    def invoke(self, cwd, command, selectors):
        # No executables or real registries: the npm result is unavailable, and
        # invalid crate names must be rejected before any public HTTP call.
        env = {"PATH": "", "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
        return subprocess.run(
            [sys.executable, *command, "--root=.", "--json", *selectors],
            cwd=cwd, env={**os.environ, **env}, capture_output=True, text=True,
            timeout=10, check=False,
        )

    def compare_entrypoints(self, cwd, alias, selectors, code):
        direct = self.invoke(cwd, [str(ROOT / "scripts" / "repo_seo_baseline.py")], selectors)
        packaged = self.invoke(cwd, ["-m", "seo_agent_suite", alias], selectors)
        self.assertEqual(direct.returncode, code, direct.stderr)
        self.assertEqual(packaged.returncode, code, packaged.stderr)
        direct_report = json.loads(direct.stdout)
        packaged_report = json.loads(packaged.stdout)
        # The clock is intentionally outside the registry-selector contract.
        for report in (direct_report, packaged_report):
            report.pop("collected_at")
        self.assertEqual(packaged_report, direct_report)
        return packaged_report

    def test_dash_prefixed_npm_selectors_survive_repeated_options_and_alias(self):
        with tempfile.TemporaryDirectory() as root:
            for alias in ("repo-baseline", "repo"):
                with self.subTest(alias=alias):
                    report = self.compare_entrypoints(
                        root, alias, ["--npm=fixture", "--npm=-demo"], 0
                    )
                    self.assertEqual(set(report["registry"]["npm"]), {"fixture", "-demo"})

    def test_rejected_dash_prefixed_crate_stays_a_structured_finding(self):
        with tempfile.TemporaryDirectory() as root:
            for alias in ("repo-baseline", "repo"):
                with self.subTest(alias=alias):
                    report = self.compare_entrypoints(root, alias, ["--crate=-demo"], 1)
                    self.assertEqual(report["errors"][0]["path"], "--crate")
                    self.assertTrue(any(f["id"] == "repo.manifest.--crate" for f in report["findings"]))
                    self.assertEqual(report["registry"]["crates"], {})


if __name__ == "__main__":
    unittest.main()
