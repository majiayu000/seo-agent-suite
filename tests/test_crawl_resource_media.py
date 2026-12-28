"""HTML crawl fallbacks are identified by the MIME essence, not its parameters."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from seo_agent_suite import cli


class CrawlResourceMediaTests(unittest.TestCase):
    page = "https://fixture.invalid/guide"
    robots = "https://fixture.invalid/robots.txt"
    sitemap = "https://fixture.invalid/maps/catalog.xml"

    def collect(self, mode, media, body, sitemap_media="application/xml"):
        site = cli.load_script("site_meta_audit.py")
        repo = cli.load_script("repo_seo_baseline.py")
        seen = []

        def response(url, **_):
            seen.append(url)
            status, kind, text = {
                self.page: (200, "text/html", "<title>Guide</title>"),
                self.robots: (200, media, body),
                self.sitemap: (200, sitemap_media, "<urlset/>"),
            }.get(url, (404, "text/plain", ""))
            return {"status": "ok" if status == 200 else "error", "http_status": status,
                    "url": url, "content_type": kind, "content_encoding": None,
                    "body_truncated": False, "body": text}

        with tempfile.TemporaryDirectory() as selected, \
                patch.object(site, "fetch", side_effect=response), \
                patch.object(repo, "http_check", side_effect=response), \
                patch.object(repo, "run_cmd", return_value={"status": "skipped"}), \
                patch("socket.getaddrinfo", side_effect=AssertionError("offline")), \
                patch("socket.socket", side_effect=AssertionError("offline")), \
                redirect_stdout(io.StringIO()) as out:
            args = (["site-meta", self.page] if mode == "site" else
                    ["repo-baseline", "--root", selected, "--homepage", self.page])
            code = cli.main([*args, "--json"])
            report = json.loads(out.getvalue())
            if mode == "repo":
                self.assertEqual(report["target"]["id"], str(Path(selected).resolve()))
        return code, report, seen

    def test_xhtml_fallback_never_supplies_rules_or_declared_sitemaps(self):
        # Valid XHTML need not contain any literal <html opening tag.
        body = ('<h:html xmlns:h="http://www.w3.org/1999/xhtml"><h:body><h:pre>\n'
                'User-agent: *\nDisallow: /guide\nSitemap: ' + self.sitemap +
                '\n</h:pre></h:body></h:html>')
        for mode in ("site", "repo"):
            with self.subTest(mode=mode):
                code, report, seen = self.collect(mode, "Application/XHTML+XML; charset=UTF-8", body)
                self.assertNotIn(self.sitemap, seen)
                if mode == "site":
                    self.assertEqual(code, 0)
                    self.assertFalse(report["checks"]["has_robots_txt"])
                    self.assertIsNone(report["assessment"]["crawl_access"]["Googlebot"]["allowed"])
                    self.assertFalse(report["checks"]["sitemap_discovery"]["complete"])
                    self.assertIn("site.crawl.sitemap.unknown", {f["id"] for f in report["findings"]})
                else:
                    self.assertEqual(code, 1)
                    self.assertEqual(report["site"][self.page]["robots"]["status"], "error")
                    self.assertEqual(report["site"][self.page]["sitemap"]["sitemap_discovery"]["declaration_count"], 0)

    def test_parameter_text_does_not_hide_real_robots_or_sitemap(self):
        body = "User-agent: *\nDisallow: /guide\nSitemap: " + self.sitemap + "\n"
        for mode in ("site", "repo"):
            with self.subTest(mode=mode):
                code, report, seen = self.collect(mode, 'text/plain; note="text/html"', body,
                                                  'application/xml; profile="https://fixture.invalid/text/html"')
                self.assertIn(self.sitemap, seen)
                self.assertEqual(code, 0)
                if mode == "site":
                    self.assertIs(report["assessment"]["crawl_access"]["Googlebot"]["allowed"], False)
                    self.assertTrue(report["checks"]["has_sitemap_xml"])
                else:
                    self.assertTrue(report["site"][self.page]["sitemap"]["present"])
