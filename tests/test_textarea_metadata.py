"""A form control's initial value is text, even when it looks like metadata."""
import json
import unittest

from test_cli_collector_limits import URL, invoke, offline_site
from seo_agent_suite.compare import compare_reports
from seo_agent_suite.comparison_metadata import validate_site_comparison_metadata


TAGS = ('<title>Example</title><meta name="robots" content="noindex">'
        '<meta name="description" content="Example"><meta property="og:title" content="Example">'
        '<link rel="canonical" href="/fake"><script type="application/ld+json">{}</script>'
        '<h1>Example heading</h1>')


class TextareaMetadataTests(unittest.TestCase):
    def audit(self, html, media="text/html"):
        with offline_site(html=html.encode("utf-8"), content_type=media):
            code, report = invoke(["site-meta", URL, "--json"])
        self.assertEqual(code, 0)
        return report

    def test_example_is_not_a_directive_or_document_metadata(self):
        for tail in ("</TextArea> <h1>Edit</h1>", ""):
            with self.subTest(tail=tail):
                report = self.audit("<title>Editor</title><textarea>" + TAGS + tail)
                self.assertEqual(report["title"], "Editor")
                self.assertFalse(report["assessment"]["indexing"]["noindex"])
                self.assertEqual(report["canonicals"], [])
                self.assertEqual(report["json_ld"], [])
                self.assertIsNone(report["meta_description"])
                self.assertEqual(report["open_graph"], {})
                self.assertEqual(report["h1"], ["Edit"] if tail else [])
                self.assertNotIn("site.assessment.noindex_declared", [row["id"] for row in report["findings"]])

    def test_real_directives_after_control_and_ordinary_text_remain_observable(self):
        report = self.audit('<title>Editor</title><h1>A<textarea>A &amp;amp; B</textarea>Z</h1>'
                            '<meta name="robots" content="noindex">')
        self.assertEqual(report["h1"], ["AA &amp; BZ"])
        self.assertTrue(report["assessment"]["indexing"]["noindex"])
        self.assertIn("site.assessment.noindex_declared", [row["id"] for row in report["findings"]])
        self.assertNotIn("textarea_markup_text", report["capture"])
        self.assertEqual(report["comparison"]["scope"]["configuration_status"], "verified")

    def test_empty_xhtml_control_does_not_hide_following_metadata(self):
        report = self.audit('<body><textarea/><h1>Edit</h1><meta name="robots" content="noindex"/></body>',
                            "application/xhtml+xml")
        self.assertEqual(report["h1"], ["Edit"])
        self.assertTrue(report["assessment"]["indexing"]["noindex"])
        self.assertNotIn("textarea_markup_text", report["capture"])

    def test_textarea_cannot_turn_a_parser_difference_into_site_changes(self):
        normal = self.audit("<h1>Page</h1>")
        captured = self.audit("<textarea>" + TAGS + "</textarea>")
        self.assertTrue(captured["capture"]["textarea_markup_text"])
        self.assertEqual(validate_site_comparison_metadata(captured), [])
        self.assertEqual(captured["comparison"]["scope"]["configuration_status"], "unknown")
        self.assertTrue(all(row["outcome"] == "fail" for row in captured["comparison"]["evaluations"]))
        ordinary, changed = [json.dumps(r).encode() for r in (normal, captured)]
        for before, after in ((ordinary, changed), (changed, ordinary), (changed, changed)):
            result = compare_reports(before, after)
            self.assertEqual((result["status"], result["changes"], result["counts"]), ("incomparable", [], None))
