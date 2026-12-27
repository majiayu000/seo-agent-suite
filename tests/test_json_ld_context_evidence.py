"""Offline site-meta output: JSON-LD contexts declare terms, not page entities."""

import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli
from seo_agent_suite.paths import load_script


class JsonLdContextEvidenceTests(unittest.TestCase):
    def capture(self, value):
        url = "https://example.invalid/"
        body = '<script type="application/ld+json">' + json.dumps(value) + "</script>"
        site = load_script("site_meta_audit.py")

        def response(target, **_):
            if target == url:
                return {"status": "ok", "url": url, "http_status": 200, "content_type": "text/html",
                        "body": body, "body_truncated": False}
            self.assertIn(target, (url + "robots.txt", url + "sitemap.xml"))
            return {"status": "error", "url": target, "http_status": 404, "body": ""}

        with patch.object(site, "fetch", side_effect=response), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["site-meta", url, "--json"]), 0)
        report = json.loads(out.getvalue())
        self.assertTrue(report["checks"]["has_json_ld"])
        self.assertTrue(report["assessment"]["json_ld_parse_valid"])
        self.assertEqual(report["json_ld_count"], 1)
        return report["json_ld"][0]

    def test_term_definitions_are_not_page_types_or_ids(self):
        row = self.capture({
            "@context": {"price": {"@id": "schema:price", "@type": "xsd:decimal"}},
            "@type": "Product", "@id": "#product", "price": "12.00",
        })
        self.assertEqual(row["types"], ["Product"])
        self.assertEqual(row["ids"], ["#product"])

    def test_scoped_and_array_contexts_do_not_hide_real_nested_evidence(self):
        context = ["https://example.invalid/vocabulary", {"term": {"@id": "schema:term", "@type": "@id"}}]
        row = self.capture([{"@context": context, "@graph": [
            {"@type": ["Article", "Thing"], "@id": "#story", "author": {
                "@context": context, "@type": "Person", "@id": "#author"}},
            {"@type": "Thing", "@id": "#story"},
        ]}])
        self.assertEqual(row["types"], ["Article", "Thing", "Person"])
        self.assertEqual(row["ids"], ["#story", "#author"])

    def test_literal_datatypes_are_not_node_types(self):
        row = self.capture({
            "@id": "#product", "@type": "Product",
            "price": {"@value": "12.00", "@type": "xsd:decimal"},
            "released": {"@value": "2024-01-01", "@type": "xsd:date"},
        })
        self.assertEqual(row["types"], ["Product"])
        self.assertEqual(row["ids"], ["#product"])

    def test_json_literal_payload_is_opaque_but_graph_siblings_remain(self):
        row = self.capture({"@graph": [
            {"@type": "Article", "@id": "#story", "sample": {
                "@type": "@json", "@value": [
                    {"@type": "Sample", "@id": "#not-a-node"},
                    {"child": {"@type": "NestedSample", "@id": "#also-literal"}},
                ],
            }},
            {"@id": "#author", "@type": "Person"},
        ]})
        self.assertEqual(row["types"], ["Article", "Person"])
        self.assertEqual(row["ids"], ["#story", "#author"])

    def test_empty_literals_are_identified_by_keyword_presence(self):
        row = self.capture([{"@value": value, "@type": "@json"} for value in (None, "", False, [])])
        self.assertEqual(row, {"status": "parsed", "top_level": "array", "types": [], "ids": []})

    def test_context_only_json_is_still_parsed_and_present(self):
        row = self.capture({"@context": {"site": {"@id": "schema:url", "@type": "@id"}}})
        self.assertEqual(row, {"status": "parsed", "top_level": "object", "types": [], "ids": []})


if __name__ == "__main__":
    unittest.main()
