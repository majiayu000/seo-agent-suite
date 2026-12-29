"""UTF-16 labels discovered in ASCII HTML metadata do not override the byte stream."""
import codecs
import json
import unittest

from test_cli_collector_limits import URL, invoke, offline_site
from seo_agent_suite.compare import compare_reports
from seo_agent_suite.comparison_metadata import validate_site_comparison_metadata

TITLE = "Café 中文"
PAGE = ('<title>' + TITLE + '</title><meta name="description" content="Intro">'
        '<link rel="canonical" href="/docs/"><meta property="og:title" content="News">'
        '<script type="application/ld+json">{}</script><h1>News</h1>')


class HtmlMetaCharsetTests(unittest.TestCase):
    def report(self, body, content_type="text/html"):
        with offline_site(html=body, content_type=content_type):
            code, report = invoke(["site-meta", URL, "--json"])
        self.assertEqual(code, 0)
        return report

    def test_duplicate_encoding_attributes_keep_the_first_value(self):
        for declaration in (
            '<meta charset="windows-1252" CHARSET="utf-8">',
            '<meta http-equiv="content-type" HTTP-EQUIV="refresh" content="text/html; charset=windows-1252">',
            '<meta http-equiv="content-type" content="text/html; charset=windows-1252" CONTENT="text/html; charset=utf-8">',
        ):
            with self.subTest(declaration=declaration):
                report = self.report((declaration + '<title>Café</title>').encode("cp1252"))
                self.assertEqual(report["title"], "Café")
                self.assertTrue(report["page"]["html_duplicate_charset"])
                self.assertEqual(validate_site_comparison_metadata(report), [])
                data = json.dumps(report).encode()
                comparison = compare_reports(data, data)
                self.assertEqual((comparison["status"], comparison["changes"]), ("incomparable", []))

    def test_matching_duplicates_and_http_charset_remain_comparable(self):
        for declaration, media in (
            ('<meta charset="utf-8" charset="utf-8">', 'text/html'),
            ('<meta charset="windows-1252" charset="utf-8">', 'text/html; charset=utf-8'),
        ):
            with self.subTest(declaration=declaration):
                report = self.report((declaration + PAGE).encode(), media)
                self.assertEqual(report["title"], TITLE)
                self.assertNotIn("html_duplicate_charset", report["page"])
                self.assertEqual(report["comparison"]["scope"]["configuration_status"], "verified")

    def test_utf16_meta_keeps_observed_html_and_records_decode_adjustment(self):
        for label in ("utf-16", "UTF-16LE", "uTf-16Be"):
            for declaration in (f'<meta charset="{label}">',
                                f'<meta http-equiv="content-type" content="text/html; charset={label}">'):
                with self.subTest(declaration=declaration):
                    report = self.report((declaration + PAGE).encode("utf-8"))
                    self.assertEqual(report["title"], TITLE)
                    self.assertEqual(report["page"]["html_meta_encoding_override"], "utf-8")
                    self.assertEqual([r["outcome"] for r in report["comparison"]["evaluations"]], ["pass"] * 5)
                    self.assertEqual(report["comparison"]["scope"]["configuration_status"], "unknown")

    def test_bom_and_transport_encoding_take_precedence_over_in_document_label(self):
        html = '<meta charset="utf-16be">' + PAGE
        for body, media in ((codecs.BOM_UTF16_LE + html.encode("utf-16-le"), "text/html"),
                            (html.encode("utf-16-le"), "text/html; charset=utf-16le"),
                            (html.encode("utf-16-be"), "text/html; charset=utf-16be"),
                            (html.encode(), "text/html; charset=UTF-8")):
            with self.subTest(media=media):
                report = self.report(body, media)
                self.assertEqual(report["title"], TITLE)
                self.assertNotIn("html_meta_encoding_override", report["page"])

    def test_other_in_document_encodings_stay_comparable(self):
        for declaration, encoding in (("", "utf-8"), ('<meta charset="utf-8">', "utf-8"),
                                      ('<meta charset="gb18030">', "gb18030")):
            with self.subTest(encoding=encoding):
                report = self.report((declaration + PAGE).encode(encoding))
                self.assertEqual(report["title"], TITLE)
                self.assertNotIn("html_meta_encoding_override", report["page"])
                self.assertEqual(report["comparison"]["scope"]["configuration_status"], "verified")

    def test_decoder_change_does_not_become_five_resolved_site_issues(self):
        old = self.report(b"<p>Only non-metadata text</p>")
        new = self.report(('<meta charset="utf-16le">' + PAGE).encode())
        self.assertEqual(validate_site_comparison_metadata(new), [])
        before, after = (json.dumps(r).encode("utf-8") for r in (old, new))
        for left, right in ((before, after), (after, before), (after, after)):
            with self.subTest(order=(left is before, right is after)):
                result = compare_reports(left, right)
                self.assertEqual((result["status"], result["changes"], result["counts"]),
                                 ("incomparable", [], None))
