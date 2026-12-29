"""HTML duplicate attributes retain the first value in site metadata."""
import copy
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
from seo_agent_suite.compare import compare_reports
from seo_agent_suite.comparison_metadata import build_site_comparison_metadata, validate_site_comparison_metadata
from test_cli_collector_limits import offline_site
from seo_agent_suite.paths import load_script

URL = "https://example.invalid/article"


class HtmlAttributePrecedenceTests(unittest.TestCase):
    def report(self, head):
        def fetch(target):
            if target == URL:
                return {"url": target, "status": "ok", "http_status": 200,
                        "content_type": "text/html", "body_truncated": False,
                        "body": f"<html><head>{head}</head><body><h1>Article</h1></body></html>"}
            return {"url": target, "status": "error", "http_status": 404,
                    "body": "", "body_truncated": False}

        with patch.object(load_script("site_meta_audit.py"), "fetch", side_effect=fetch), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["site-meta", URL, "--json"]), 0)
        return json.loads(out.getvalue())

    def test_later_content_cannot_create_or_hide_noindex(self):
        for first, ignored, expected in (("index", "noindex", False), ("noindex", "index", True)):
            with self.subTest(first=first):
                result = self.report(f'<meta name="robots" content="{first}" CONTENT="{ignored}">')
                self.assertEqual(result["robots_meta"], first)
                self.assertIs(result["assessment"]["indexing"]["noindex"], expected)
                self.assertEqual("site.assessment.noindex_declared" in {f["id"] for f in result["findings"]},
                                 expected)

    def test_first_href_controls_canonical_and_real_second_declaration_is_retained(self):
        result = self.report('<link rel="canonical" href="/article" HREF="/other">')
        self.assertEqual(result["canonical"], "/article")
        self.assertEqual(result["assessment"]["canonical"]["status"], "self")
        result = self.report('<link rel="canonical" href="/article"><link rel="canonical" href="/other">')
        self.assertEqual(result["assessment"]["canonical"]["status"], "conflicting")

    def test_empty_first_attribute_is_not_overwritten(self):
        result = self.report('<meta name="description" content CONTENT="not the description">')
        self.assertIsNone(result["meta_description"])
        self.assertFalse(result["checks"]["has_meta_description"])

    def test_recorded_revisions_cannot_be_compared_as_site_changes(self):
        with offline_site(), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["site-meta", "https://example.com/docs/", "--json"]), 0)
        current = json.loads(out.getvalue())
        metadata = current["comparison"]
        self.assertEqual(metadata["producer"]["ruleset_version"], "2")
        self.assertEqual(metadata["scope"]["method"], "raw_html_lexical_presence_v2")
        self.assertEqual(metadata["scope"]["configuration_status"], "verified")
        historical = copy.deepcopy(current)
        del historical["capture"]["html_attribute_policy"]
        scope = metadata["scope"]
        policy = {**scope["limits"], "request_headers": scope["request_headers"]}
        historical["comparison"] = build_site_comparison_metadata(historical, historical["url"], policy)
        self.assertEqual(historical["comparison"]["producer"]["ruleset_version"], "1")
        current_bytes, historical_bytes = (json.dumps(r).encode() for r in (current, historical))
        for data in (current_bytes, historical_bytes):
            self.assertEqual(compare_reports(data, data)["status"], "comparable")
        for pair in ((historical_bytes, current_bytes), (current_bytes, historical_bytes)):
            result = compare_reports(*pair)
            self.assertEqual(result["status"], "incomparable")
            self.assertEqual(result["changes"], [])
            self.assertEqual({reason["code"] for reason in result["reasons"]}, {"producer_mismatch", "scope_mismatch"})
        current["capture"]["html_attribute_policy"] = "unsupported"
        self.assertTrue(validate_site_comparison_metadata(current))

    def test_revision_two_schema_changes_only_identity_and_pins_declared_inventory(self):
        base = ROOT / "references"
        old = json.loads((base / "comparison-metadata.schema.json").read_text())
        new = json.loads((base / "comparison-metadata-v2.schema.json").read_text())
        self.assertEqual(new["properties"]["producer"]["properties"]["ruleset_version"].pop("const"), "2")
        self.assertEqual(new["properties"]["scope"]["properties"]["method"].pop("const"), "raw_html_lexical_presence_v2")
        old["properties"]["producer"]["properties"]["ruleset_version"].pop("const")
        old["properties"]["scope"]["properties"]["method"].pop("const")
        declared = old["properties"]["scope"]["properties"]["rule_ids"]["const"]
        self.assertEqual(new["properties"]["evaluations"].pop("allOf"), [{
            "prefixItems": [{"properties": {"rule_id": {"const": rule_id}}} for rule_id in declared],
        }])
        for schema in (old, new):
            del schema["title"]
        self.assertEqual(new, old)
