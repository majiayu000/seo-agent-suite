"""Exercise HTML decoding through the site-meta CLI with synthetic HTTP bytes."""
import codecs
import json
import unittest

from test_cli_collector_limits import URL, invoke, offline_site
from seo_agent_suite.compare import compare_reports
from seo_agent_suite.comparison_metadata import validate_site_comparison_metadata


class HtmlByteOrderMarkTests(unittest.TestCase):
    def report(self, body, content_type="text/html"):
        with offline_site(html=body, content_type=content_type):
            code, report = invoke(["site-meta", URL, "--json"])
        self.assertEqual(code, 0)
        return report

    def test_utf8_signature_does_not_move_implicit_head_to_body(self):
        html = '<html><link rel="canonical" href="/docs/"><body>Article</body></html>'
        result = self.report(codecs.BOM_UTF8 + html.encode())
        self.assertEqual(result["canonicals"][0]["location"], "head")
        self.assertEqual(result["assessment"]["canonical"]["status"], "self")

    def test_signatures_override_conflicting_header_and_meta(self):
        title = "Café 中文\ufeff内"
        html = f'<meta charset="windows-1252"><title>{title}</title>'
        for prefix, encoding in ((codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_LE, "utf-16-le"),
                                 (codecs.BOM_UTF16_BE, "utf-16-be")):
            for content_type in ("text/html", "Text/HTML; charset=iso-8859-1"):
                with self.subTest(encoding=encoding, content_type=content_type):
                    result = self.report(prefix + html.encode(encoding), content_type)
                    self.assertEqual(result["title"], title)
                    self.assertTrue(result["checks"]["has_title"])
                    self.assertEqual(result["page"]["html_bom_encoding"],
                                     "utf-8-sig" if encoding == "utf-8" else "utf-16")

    def test_no_signature_keeps_http_charset_ahead_of_meta(self):
        html = '<meta charset="utf-8"><title>Café</title>'
        result = self.report(html.encode("windows-1252"), "text/html; charset=windows-1252")
        self.assertEqual(result["title"], "Café")

    def test_bom_decoding_cannot_look_like_a_content_change_against_older_rules(self):
        html = "<title>Title</title>".encode()
        ordinary, marked = (self.report(prefix + html) for prefix in (b"", codecs.BOM_UTF8))
        self.assertNotIn("html_bom_encoding", ordinary["page"])
        self.assertEqual(ordinary["comparison"]["scope"]["configuration_status"], "verified")
        self.assertEqual(marked["comparison"]["scope"]["configuration_status"], "unknown")
        self.assertEqual(validate_site_comparison_metadata(marked), [])
        old, new = (json.dumps(obj).encode() for obj in (ordinary, marked))
        self.assertEqual(compare_reports(old, old)["status"], "comparable")
        self.assertEqual(compare_reports(old, new)["status"], "incomparable")

    def test_text_resource_does_not_opt_in_to_html_decoding(self):
        report = self.report(codecs.BOM_UTF8 + b"<title>plain text</title>", "text/plain")
        self.assertNotIn("html_bom_encoding", report["page"])
        self.assertNotIn("title", report)
