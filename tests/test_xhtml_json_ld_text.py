"""XHTML script character data and HTML script raw text are different inputs."""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from test_cli_collector_limits import URL, invoke, offline_site


class XhtmlJsonLdTextTests(unittest.TestCase):
    def audit(self, source, media="application/xhtml+xml"):
        page = ('<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Notes</title>'
                '<script type="application/ld+json">' + source + '</script></head>'
                '<body><h1>Notes</h1></body></html>').encode()
        with offline_site(html=page, content_type=media) as site:
            code, report = invoke(["site-meta", URL, "--json"])
            with patch.object(sys, "argv", ["site_meta_audit.py", URL, "--json", "--fail-on", "error"]), \
                    redirect_stdout(io.StringIO()) as output:
                gate = site.main()
            self.assertEqual(json.loads(output.getvalue())["json_ld"], report["json_ld"])
        self.assertEqual(code, 0)
        self.assertTrue(report["checks"]["has_json_ld"])
        self.assertEqual(report["comparison"]["scope"]["configuration_status"], "verified")
        row = next(r for r in report["comparison"]["evaluations"] if r["rule_id"] == "site.meta.json_ld")
        self.assertEqual(row["outcome"], "pass")
        return report, gate

    def test_xhtml_cdata_is_text_and_does_not_fail_the_error_gate(self):
        report, gate = self.audit('<![CDATA[{"@type":"Article","@id":"urn:article:1"}]]>')
        self.assertEqual((report["assessment"]["json_ld_parse_valid"], gate), (True, 0))
        self.assertEqual(report["json_ld"], [{"status": "parsed", "top_level": "object",
                                              "types": ["Article"], "ids": ["urn:article:1"]}])
        self.assertNotIn("site.assessment.json_ld_parse_error", [f["id"] for f in report["findings"]])

    def test_mixed_text_and_adjacent_sections_decode_exactly_once(self):
        source = ('{"@type":"Art<![CDATA[ic]]><![CDATA[le]]>","@id":"urn:'
                  'A&amp;B<![CDATA[&amp;C]]>"}')
        report, gate = self.audit(source, "application/xhtml+xml; charset=utf-8")
        self.assertEqual(gate, 0)
        self.assertEqual(report["json_ld"][0]["types"], ["Article"])
        self.assertEqual(report["json_ld"][0]["ids"], ["urn:A&B&amp;C"])

    def test_html_keeps_cdata_delimiters_as_literal_script_source(self):
        report, gate = self.audit('<![CDATA[{"@type":"Article"}]]>', "text/html")
        self.assertEqual((report["json_ld"][0]["status"], gate), ("invalid_json", 1))

    def test_empty_and_invalid_json_stay_distinct_after_xml_extraction(self):
        for body, status in ((" ", "empty"), ("{", "invalid_json")):
            with self.subTest(body=body):
                report, gate = self.audit("<![CDATA[" + body + "]]>")
                self.assertEqual((report["json_ld"][0]["status"], gate), (status, 1))

    def test_end_tag_text_inside_cdata_cannot_end_xml_script(self):
        report, gate = self.audit('<![CDATA[{"name":"Example </script> text","@type":"Article"}]]>')
        self.assertEqual((gate, report["json_ld"][0]["types"]), (0, ["Article"]))

    def test_ordinary_xml_character_reference_and_html_raw_text(self):
        for media, identifier in (("application/xhtml+xml", "urn:A&B"), ("text/html", "urn:A&amp;B")):
            with self.subTest(media=media):
                report, gate = self.audit('{"@id":"urn:A&amp;B"}', media)
                self.assertEqual((gate, report["json_ld"][0]["ids"]), (0, [identifier]))

    def test_multiple_blocks_preserve_order_and_ignore_template(self):
        source = ('<![CDATA[{"@type":"One"}]]></script><template><script type="application/ld+json">'
                  '<![CDATA[{"@type":"Dormant"}]]></script></template><script type="application/ld+json">'
                  '{"@type":"Two"}')
        report, gate = self.audit(source)
        self.assertEqual((gate, [b["types"] for b in report["json_ld"]]), (0, [["One"], ["Two"]]))

    def test_malformed_document_and_element_content_are_not_repaired(self):
        for suffix in ("<unclosed>", "<span/>"):
            with self.subTest(suffix=suffix):
                report, gate = self.audit('<![CDATA[{"@type":"Article"}]]>' + suffix)
                self.assertEqual((gate, report["json_ld"][0]["status"]), (1, "invalid_json"))
