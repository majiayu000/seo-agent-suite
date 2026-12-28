"""A blank version cannot establish an npm version match or mismatch."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli
from seo_agent_suite.paths import load_script


class BlankNpmVersionTests(unittest.TestCase):
    def audit(self, local, published, *, private=False):
        collector = load_script("repo_seo_baseline.py")
        origin = "https://github.com/example/demo"
        manifest = {"name": "demo", "version": local, "private": private}
        def run(args, **kwargs):
            if args[0] == "npm":
                return {"status": "ok", "stdout": json.dumps({
                    "name": "demo", "version": published, "repository": origin,
                })}
            if args[:3] == ["git", "remote", "get-url"]:
                return {"status": "ok", "stdout": origin}
            return {"status": "skipped"}

        out = io.StringIO()
        with (patch.object(collector, "run_cmd", side_effect=run),
              patch.object(collector, "collect_manifests", return_value={"npm": [manifest], "errors": []}),
              patch.object(collector, "collect_readmes", return_value=[]),
              patch.object(collector, "collect_community_files", return_value={}),
              redirect_stdout(out)):
            args = ["repo-baseline", "--root", str(ROOT), "--json"]
            if private:
                args.extend(["--npm", "demo"])
            self.assertEqual(cli.main(args), 0)  # Registry evidence is advisory.
        result = json.loads(out.getvalue())
        row = result["registry"]["npm"]["demo"]
        finding = next(f for f in result["findings"] if f["id"] == "repo.registry.npm.demo")
        return row, finding

    def test_no_blank_local_version_comparison(self):
        for blank in ("", " \t "):
            for private in (False, True):
                with self.subTest(blank=blank, private=private):
                    row, finding = self.audit(blank, "1.2.3", private=private)
                    self.assertIsNone(row["local_version"])
                    self.assertEqual(row["published_version"], "1.2.3")
                    self.assertNotIn("version_matches", row)
                    self.assertEqual(finding["status"], "pass")  # Source still matches.

    def test_blank_registry_version_is_unusable_response(self):
        for blank in ("", " \t "):
            for local in ("1.2.3", blank):
                with self.subTest(blank=blank, local=local):
                    row, finding = self.audit(local, blank)
                    self.assertEqual(row["status"], "error")
                    self.assertIsNone(row["repository_matches"])
                    self.assertNotIn("published_version", row)
                    self.assertNotIn("version_matches", row)
                    self.assertEqual(finding["status"], "unknown")

    def test_real_observed_versions_still_compare(self):
        for published, expected in (("1.2.3", True), ("2.0.0", False)):
            with self.subTest(published=published):
                row, finding = self.audit("1.2.3", published)
                self.assertIs(row["version_matches"], expected)
                self.assertEqual(finding["status"], "pass")
