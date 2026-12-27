"""Relative HTML links with meaningful empty path segments, via the installed CLI."""
import unittest

from test_cli_collector_limits import URL, invoke, offline_site


class HtmlLinkPathSegmentTests(unittest.TestCase):
    def report(self, links):
        with offline_site(html=f"<head>{links}</head>".encode()):
            code, result = invoke(["site-meta", URL, "--json"])
        self.assertEqual(code, 0)
        return result

    def test_distinct_canonical_paths_do_not_collapse(self):
        report = self.report('<link rel="canonical" href="parts//index">'
                             '<link rel="canonical" href="parts/index">')
        info = report["assessment"]["canonical"]
        self.assertEqual(info["status"], "conflicting")
        self.assertEqual(info["targets"], [URL + "parts//index", URL + "parts/index"])
        self.assertIn("site.assessment.canonical_conflicting", {f["id"] for f in report["findings"]})

    def test_relative_base_and_alternate_keep_empty_segments(self):
        report = self.report('<base href="catalog//2026/"><link rel="alternate" hreflang="fr" '
                             'href="../fr//guide?q=one//two#part">')
        self.assertEqual(report["hreflang"][0]["resolved_url"], URL + "catalog//fr//guide?q=one//two#part")
        self.assertEqual(report["hreflang"][0]["href"], "../fr//guide?q=one//two#part")

    def test_dot_segments_consume_one_segment_including_empty_segments(self):
        for href, suffix in (("a//../b", "a/b"), ("a///./b", "a///b"),
                             ("a///../", "a//"), ("a/%2F//b", "a/%2F//b")):
            with self.subTest(href=href):
                report = self.report(f'<link rel="canonical" href="{href}">')
                self.assertEqual(report["canonicals"][0]["resolved_url"], URL + suffix)

    def test_leading_empty_base_segments_cannot_become_an_authority(self):
        report = self.report('<base href="https://base.invalid//group//">'
                             '<link rel="canonical" href="index">'
                             '<link rel="alternate" hreflang="en" href="//other.invalid/a//b">')
        self.assertEqual(report["canonicals"][0]["resolved_url"], "https://base.invalid//group//index")
        self.assertEqual(report["hreflang"][0]["resolved_url"], "https://other.invalid/a//b")

    def test_parent_traversal_clamps_at_root_but_preserves_following_empty_segments(self):
        report = self.report('<base href="https://base.invalid/">'
                             '<link rel="canonical" href="../../..//still-a-path">')
        self.assertEqual(report["canonicals"][0]["resolved_url"], "https://base.invalid//still-a-path")

    def test_query_only_rooted_and_absolute_references_keep_their_own_semantics(self):
        for href, expected in (("?v=1", "https://base.invalid/a//?v=1"),
                               ("/x//y", "https://base.invalid/x//y"),
                               ("https://other.invalid/x//y", "https://other.invalid/x//y")):
            with self.subTest(href=href):
                report = self.report(f'<base href="https://base.invalid/a//"><link rel="canonical" href="{href}">')
                self.assertEqual(report["canonicals"][0]["resolved_url"], expected)
