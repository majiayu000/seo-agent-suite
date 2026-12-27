"""An explicit empty query is different from both an inherited and a missing query."""
import json
import unittest

from test_cli_collector_limits import URL, invoke, offline_site
from seo_agent_suite.compare import compare_reports


class HtmlEmptyQueryTests(unittest.TestCase):
    def report(self, links):
        with offline_site(html=f"<head>{links}</head>".encode()):
            code, report = invoke(["site-meta", URL, "--json"])
        self.assertEqual(code, 0)
        return report

    def test_clear_inherited_query_without_merging_canonical_declarations(self):
        report = self.report('<base href="?campaign=summer"><link rel="canonical" href="?">'
                             '<link rel="canonical" href="?campaign=summer">')
        info = report["assessment"]["canonical"]
        self.assertEqual(info["targets"], [URL + "?", URL + "?campaign=summer"])
        self.assertEqual(info["status"], "conflicting")
        self.assertIn("site.assessment.canonical_conflicting", [row["id"] for row in report["findings"]])
        self.assertTrue(report["checks"]["has_canonical"])
        data = json.dumps(report).encode()
        self.assertEqual(compare_reports(data, data)["status"], "comparable")

    def test_no_query_and_empty_query_are_distinct_when_testing_self(self):
        for href, status in (("/docs/", "self"), ("?", "other"), ("?#", "other")):
            with self.subTest(href=href):
                info = self.report(f'<link rel="canonical" href="{href}">')["assessment"]["canonical"]
                self.assertEqual(info["status"], status)
                self.assertEqual(info["targets"], [URL if status == "self" else URL + "?"])

    def test_resolution_preserves_empty_query_for_base_paths_fragments_and_alternates(self):
        for base, href, expected in (
            ("guide?campaign=summer", "?#part", "guide?#part"),
            ("guide?", "#part?key", "guide?#part?key"),
            ("guide?campaign=summer", "#part?", "guide?campaign=summer#part?"),
            ("guide?", "../next?", "/next?"),
            ("dir//guide?", "next?#part", "dir//next?#part"),
            ("guide?", "/root?", "/root?"),
            ("guide?", "//other.invalid/path?", "https://other.invalid/path?"),
            ("guide?", "https://other.invalid/abs?", "https://other.invalid/abs?"),
            ("guide?", "?q=?", "guide?q=?"),
        ):
            with self.subTest(base=base, href=href):
                report = self.report(f'<base href="{base}"><link rel="alternate" hreflang="fr" href="{href}">')
                absolute = expected if expected.startswith("https:") else (
                    "https://example.com" + expected if expected.startswith("/") else URL + expected)
                self.assertEqual(report["hreflang"][0]["resolved_url"], absolute)
