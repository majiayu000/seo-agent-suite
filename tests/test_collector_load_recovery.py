"""A failed collector import must not poison later audits in the same process."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli
from seo_agent_suite.paths import load_script


class CollectorLoadRecoveryTests(unittest.TestCase):
    def test_repo_audit_retries_after_a_dependency_is_restored(self):
        with (tempfile.TemporaryDirectory() as root, patch.dict(sys.modules),
              patch.object(sys, "path", list(sys.path)), patch.dict(os.environ, {"PATH": ""})):
            sys.modules.pop("repo_seo_baseline", None)
            sys.modules["public_http"] = None
            args = ["repo-baseline", "--root", root, "--json"]
            with self.assertRaisesRegex(ModuleNotFoundError, "public_http"):
                cli.main(args)

            del sys.modules["public_http"]
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(cli.main(args), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report["target"], {"kind": "repo", "id": str(Path(root).resolve())})
            self.assertEqual(report["status"], "ok")
            self.assertIs(load_script("repo_seo_baseline.py"), sys.modules["repo_seo_baseline"])

    def test_failed_replacement_restores_the_previous_cache_entry(self):
        other = ModuleType("repo_seo_baseline")
        other.__file__ = str(ROOT / "different-layout" / "repo_seo_baseline.py")
        for previous in (other, None):
            with (self.subTest(previous=previous), patch.dict(sys.modules),
                  patch.object(sys, "path", list(sys.path))):
                sys.modules["repo_seo_baseline"] = previous
                sys.modules["public_http"] = None
                with self.assertRaisesRegex(ModuleNotFoundError, "public_http"):
                    load_script("repo_seo_baseline.py")
                self.assertIs(sys.modules["repo_seo_baseline"], previous)


if __name__ == "__main__":
    unittest.main()
