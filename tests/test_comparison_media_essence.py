"""Content-Type evidence for a comparison must identify a concrete media type."""
import json
import unittest

from seo_agent_suite import SCHEMA_VERSION, __version__
from seo_agent_suite.compare import compare_reports
from seo_agent_suite.comparison_metadata import RULES, build_site_comparison_metadata


def captured(media, present, encoding=None):
    url = "https://fixture.invalid/"
    report = {
        "schema_version": SCHEMA_VERSION, "tool_version": __version__,
        "url": url, "target": {"kind": "site", "id": url},
        "page": {"status": "ok", "http_status": 200, "url": url,
                 "content_type": media, "content_encoding": encoding, "body_truncated": False},
        "capture": {"scope": "raw_html", "rendered": False, "body_truncated": False,
                    "html_attribute_policy": "first_wins"},
        "checks": {key: present for _, key in RULES}, "findings": [],
    }
    policy = {"max_body_bytes": 1000, "timeout_seconds": 5, "max_redirects": 2,
              "request_headers": {"User-Agent": "fixture", "Accept": "*/*"}}
    report["comparison"] = build_site_comparison_metadata(report, url, policy)
    return report


class ComparisonMediaEvidenceTests(unittest.TestCase):
    def test_invalid_essence_is_unknown_not_a_non_html_skip(self):
        for media in ("html", "/html", "text/", "text/ht ml", "text/html, image/png",
                      "text/html/extra", "*/*", "text/*", "\u00a0text/html"):
            with self.subTest(media=media):
                block = captured(media, False)["comparison"]
                self.assertEqual(block["collection"]["completion"], "unknown")
                self.assertEqual(block["collection"]["reasons"], ["unknown_media_type"])
                self.assertEqual([(row["outcome"], row["completion"], row["reason"])
                                  for row in block["evaluations"]],
                                 [("unknown", "incomplete", "unknown_media_type")] * 5)

    def test_only_supported_html_can_publish_a_resolution(self):
        prior = json.dumps(captured("text/html", False)).encode()
        for media, comparable in ((" \tTeXt/HTML\t; charset=UTF-8", True),
                                 ("\u00a0text/html", False), ("text/html\u00a0", False)):
            with self.subTest(media=media):
                result = compare_reports(prior, json.dumps(captured(media, True)).encode())
                if comparable:
                    self.assertEqual(result["counts"]["resolved"], 5)
                else:
                    self.assertEqual(result["status"], "incomparable")
                    self.assertIsNone(result["counts"])
                    self.assertEqual(result["changes"], [])

    def test_known_non_html_and_unsupported_encoding_keep_their_meaning(self):
        for media, encoding, outcome, reason in (
            ("Application/Problem+JSON; charset=utf-8", None, "skip", "non_html"),
            ("text/html", "gzip", "unknown", "unsupported_encoding"),
            ("APPLICATION/GZIP", None, "unknown", "unsupported_encoding"),
        ):
            with self.subTest(media=media, encoding=encoding):
                block = captured(media, True, encoding)["comparison"]
                self.assertEqual([(r["outcome"], r["reason"]) for r in block["evaluations"]],
                                 [(outcome, reason)] * 5)
