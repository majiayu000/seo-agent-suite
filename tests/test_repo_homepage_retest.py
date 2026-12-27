"""Offline CLI replay of site findings from the repository baseline."""
import io
import json
import shlex
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli
from seo_agent_suite.report import findings_from_repo_baseline


class RepoHomepageRetestTests(unittest.TestCase):
    def invoke(self, argv, *, repaired=False):
        repo = cli.load_script("repo_seo_baseline.py")

        def resources(homepage):
            return {
                key: [{"url": homepage.split("/docs")[0] + "/" + name,
                       "status": "ok" if repaired else "error", "present": repaired}]
                for key, name in (("robots_txt", "robots.txt"), ("sitemap_xml", "sitemap.xml"))
            }

        with patch.object(repo, "run_cmd", return_value={"status": "skipped"}), \
                patch.object(repo, "http_check", side_effect=lambda url: {
                    "status": "ok" if repaired else "error", "url": url}), \
                patch.object(repo, "crawl_resource_checks", side_effect=resources), \
                redirect_stdout(io.StringIO()) as output:
            code = cli.main(argv)
        return code, json.loads(output.getvalue())

    def test_generated_commands_retest_the_failed_homepage_and_its_resources(self):
        urls = ("https://site.invalid/docs/one/?a=two&b=three",
                "https://site.invalid/docs/team's-guide")
        with tempfile.TemporaryDirectory(prefix="suite with spaces ") as root:
            flags = [arg for url in urls for arg in ("--homepage", url)]
            code, report = self.invoke(["repo-baseline", "--root", root, "--max-input-bytes",
                                        "0", *flags, "--json"])
            self.assertEqual(code, 1)
            errors = [f for f in report["findings"] if f["surface"] == "site"]
            self.assertEqual(len(errors), 6)
            for finding in errors:
                with self.subTest(error=finding["evidence"]):
                    command, *args = shlex.split(finding["action"]["retest"])
                    self.assertEqual(command, "seo-agent")
                    code, replay = self.invoke(args)
                    self.assertEqual(code, 1)
                    self.assertIn(finding["evidence"][0]["value"], replay["errors"])
                    self.assertEqual(replay["max_input_bytes"], 0)
                    self.assertEqual(len(replay["site"]), 1)
                    self.assertIn(next(iter(replay["site"])), urls)
                    code, fixed = self.invoke(args, repaired=True)
                    self.assertEqual((code, fixed["errors"]), (0, []))
                    self.assertEqual(fixed["site"].keys(), replay["site"].keys())

    def test_redacted_homepage_and_collisions_do_not_generate_a_different_retest(self):
        plain = "https://site.invalid/docs/"
        redacted = "https://fixture-user@site.invalid/docs/"
        with tempfile.TemporaryDirectory() as root:
            for urls in ((redacted,), (plain, redacted), (redacted, plain)):
                with self.subTest(urls=urls):
                    flags = [arg for url in urls for arg in ("--homepage", url)]
                    code, report = self.invoke(["repo-baseline", "--root", root, *flags, "--json"])
                    self.assertEqual(code, 1)
                    self.assertNotIn("fixture-user", json.dumps(report))
                    errors = [f for f in report["findings"] if f["surface"] == "site"]
                    self.assertTrue(errors)
                    for finding in errors:
                        self.assertNotIn("retest", finding["action"])
                        self.assertIn("--homepage", finding["action"]["summary"])

    def test_legacy_site_error_does_not_guess_homepage_from_resource_url(self):
        row = findings_from_repo_baseline({"root": "/repo", "errors": [{
            "surface": "site", "resource": "sitemap", "url": "https://site.invalid/sitemap.xml",
        }]})[0]
        self.assertNotIn("retest", row["action"])
        self.assertIn("--homepage", row["action"]["summary"])
