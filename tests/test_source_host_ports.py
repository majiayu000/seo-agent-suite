"""Offline CLI coverage for source-host versus project-site crawl scope."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from seo_agent_suite import cli
from seo_agent_suite.paths import load_script


class SourceHostScopeTests(unittest.TestCase):
    def audit(self, urls):
        collector = load_script("repo_seo_baseline.py")
        unavailable = {"status": "error", "present": False, "reason": "fixture unavailable"}
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as root, \
                patch.object(collector, "run_cmd", return_value={"status": "skipped"}), \
                patch.object(collector, "http_check", return_value={"status": "ok"}) as page, \
                patch.object(collector, "crawl_resource_checks", return_value={
                    "robots_txt": [unavailable], "sitemap_xml": [unavailable],
                }) as crawl, redirect_stdout(output):
            argv = ["repo-baseline", "--root", root, "--json"]
            for url in urls:
                argv.extend(["--homepage", url])
            code = cli.main(argv)
        self.assertEqual(page.call_count, len(urls))
        return code, json.loads(output.getvalue()), [call.args[0] for call in crawl.call_args_list]

    def test_default_port_spellings_skip_platform_wide_resources(self):
        urls = ["https://github.com/owner/project", "https://GITHUB.com:443/owner/project",
                "http://www.npmjs.com:80/package/demo", "https://pypi.org:443/project/demo/"]
        code, result, crawled = self.audit(urls)
        self.assertEqual(crawled, [])
        self.assertEqual((code, result["status"], result["errors"]), (0, "ok", []))
        for url in urls:
            for resource in ("robots", "sitemap"):
                self.assertEqual(result["site"][url][resource]["status"], "skipped")

    def test_distinct_origins_still_collect_and_propagate_failures(self):
        urls = ["https://github.com:8443/owner/project", "http://github.com:443/example",
                "https://github.com.docs.example:443/project", "https://docs.example:443"]
        code, result, crawled = self.audit(urls)
        self.assertEqual(crawled, urls)
        self.assertEqual((code, result["status"]), (1, "error"))
        self.assertEqual(len(result["errors"]), 2 * len(urls))


if __name__ == "__main__":
    unittest.main()
