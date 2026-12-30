"""A historical unknown marker cannot override independently known redaction."""
import unittest

from seo_agent_suite import SCHEMA_VERSION, __version__
from seo_agent_suite.comparison_metadata import (
    build_site_comparison_metadata, validate_site_comparison_metadata,
)


class RedactionProvenanceTests(unittest.TestCase):
    def test_unknown_marker_cannot_erase_observed_userinfo(self):
        safe = "https://fixture.invalid/"
        original = "https://sample@fixture.invalid/"
        for status, code in (("ok", 200), ("error", 404)):
            with self.subTest(status=status):
                report = {"url": safe, "target": {"kind": "site", "id": safe},
                          "schema_version": SCHEMA_VERSION, "tool_version": __version__,
                          "page": {"url": safe, "status": status, "http_status": code},
                          "findings": []}
                block = report["comparison"] = build_site_comparison_metadata(report, original, None)
                self.assertEqual(block["provenance"]["url_redaction"], "applied")
                self.assertEqual(validate_site_comparison_metadata(report, original), [])
                block["provenance"]["url_redaction"] = "unknown"
                self.assertIn("invalid provenance: disagrees with containing evidence or contract",
                              validate_site_comparison_metadata(report, original))
