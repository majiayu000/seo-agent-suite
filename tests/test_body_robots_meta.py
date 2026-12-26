"""Googlebot directives observed in raw HTML, exercised via the package CLI."""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite.cli import main
from seo_agent_suite.paths import load_script

URL = "https://example.invalid/article"
DIRECTIVE = '<meta name="GoogleBot" content="NOINDEX">'


class BodyRobotsMetaTests(unittest.TestCase):
    def report(self, html, *, status=200, truncated=False, headers=(), disallow=False):
        site = load_script("site_meta_audit.py")

        def fetch(target):
            if target == URL:
                return {"url": target, "status": "ok", "http_status": status, "content_type": "text/html",
                        "body_truncated": truncated, "x_robots_tag": list(headers), "body": html}
            if disallow and target.endswith("/robots.txt"):
                return {"url": target, "status": "ok", "http_status": 200, "content_type": "text/plain",
                        "body_truncated": False, "body": "User-agent: *\nDisallow: /article\n"}
            return {"url": target, "status": "error", "http_status": 404, "body": ""}

        with patch.object(site, "fetch", side_effect=fetch), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["site-meta", URL, "--json"]), 0)
        return json.loads(out.getvalue())

    def test_directive_in_explicit_or_omitted_body_is_observed(self):
        for start in ("<html><head></head><body>", "<html><head></head><main>",
                      "<html><head></head>Article", "<main>"):
            with self.subTest(start=start):
                report = self.report(start + DIRECTIVE, disallow=True)
                info = report["assessment"]["indexing"]
                self.assertIs(info["noindex"], True)
                self.assertEqual(info["indexed"], "unknown")
                self.assertEqual(info["evidence"], [{"source": "meta", "value": "NOINDEX"}])
                self.assertEqual(report["robots_meta_declarations"][0]["location"], "body")
                ids = {f["id"] for f in report["findings"]}
                self.assertIn("site.assessment.noindex_declared", ids)
                self.assertIn("site.assessment.noindex_hidden_by_robots", ids)

    def test_positive_body_evidence_survives_partial_capture_and_conflicting_rules(self):
        html = '<head><meta name="robots" content="index"></head><body><meta name="robots" content="none">'
        for options in ({"truncated": True}, {"status": 206}):
            with self.subTest(options=options):
                info = self.report(html, headers=("googlebot: index",), **options)["assessment"]["indexing"]
                self.assertIs(info["noindex"], True)
                self.assertEqual([e["value"] for e in info["evidence"]], ["index", "none", "googlebot: index"])

    def test_other_crawler_inert_content_and_canonical_scope(self):
        html = ('<head></head><body><template>' + DIRECTIVE + '</template><!--' + DIRECTIVE + '-->'
                '<script type="text/plain">' + DIRECTIVE + '</script><meta name="googlebot-news" content="noindex">'
                '<meta name="robots" content="max-image-preview: none"><link rel="canonical" href="/article">')
        for options, expected in (({}, False), ({"truncated": True}, None), ({"status": 206}, None)):
            with self.subTest(options=options):
                report = self.report(html, **options)
                self.assertIs(report["assessment"]["indexing"]["noindex"], expected)
                self.assertNotIn("site.assessment.noindex_declared", {f["id"] for f in report["findings"]})
                self.assertEqual(report["assessment"]["canonical"]["targets"], [])

    def test_location_between_or_after_sections_remains_outside(self):
        html = "<head></head>" + DIRECTIVE + "<body><p>Article</p></body>" + DIRECTIVE
        report = self.report(html)
        self.assertEqual([m["location"] for m in report["robots_meta_declarations"]],
                         ["outside_head_body", "outside_head_body"])
        self.assertIsNone(report["assessment"]["indexing"]["noindex"])
        self.assertEqual(report["assessment"]["indexing"]["evidence"][0]["location"], "outside_head_body")
