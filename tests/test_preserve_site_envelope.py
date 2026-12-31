"""Reprocessing saved site envelopes must not erase evidence or widen a retest."""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from seo_agent_suite.report import enrich_site_result


class PreserveSiteEnvelopeTests(unittest.TestCase):
    def test_round_trip_preserves_assessment_severity_state_and_pointer(self):
        for severity, expected in (("error", ("high", "fail", "partial")),
                                   ("warning", ("medium", "unknown", "ok")),
                                   ("info", ("info", "unknown", "ok"))):
            with self.subTest(severity=severity):
                raw = {"url": "https://fixture.invalid/", "page": {"status": "ok"},
                       "capture": {"scope": "raw_response"}, "findings": [{
                           "code": "fixture", "message": "Recorded observation",
                           "confidence": "Confirmed", "severity": severity, "evidence": "page"}]}
                saved = json.loads(json.dumps(enrich_site_result(raw)))
                previous = copy.deepcopy(saved)
                replayed = enrich_site_result(saved)
                row, = replayed["findings"]
                self.assertEqual((row["severity"], row["status"], replayed["status"]), expected)
                self.assertEqual(row["evidence"], [{"kind": "json_pointer", "path": "/page"}])
                self.assertEqual(replayed, previous)
                self.assertEqual(saved, previous)

    def test_partial_headers_do_not_skip_raw_enrichment(self):
        result = {"url": "https://fixture.invalid/", "page": {"status": "ok"},
                  "capture": {"scope": "raw_response"}, "schema_version": "1.0",
                  "target": {"kind": "site", "id": "https://fixture.invalid/"},
                  "tool_version": "0.2.0", "status": "ok", "findings": [{
                      "code": "noindex_declared", "severity": "error", "evidence": "page"}]}
        saved = enrich_site_result(result)
        self.assertEqual(saved["status"], "partial")
        self.assertEqual(saved["findings"][0]["id"], "site.assessment.noindex_declared")

    def test_partial_headers_cannot_hide_failed_fetch(self):
        url = "https://fixture.invalid/"
        raw = {"url": url, "page": {"status": "error", "reason": "Synthetic failure"}}
        expected = enrich_site_result(raw)
        for target, status, findings in (
            ({"kind": "site"}, "ok", []),
            ({"kind": "site", "id": url}, "ok", []),
            ({"kind": "site", "id": url}, "error", []),
            ({"kind": "site", "id": url}, "error", [{"id": "site.fetch.failed", "status": "error"}]),
        ):
            with self.subTest(target=target, status=status, findings=findings):
                decorated = {**raw, "schema_version": "1.0", "tool_version": "0.2.0",
                             "target": target, "status": status, "findings": findings}
                before = copy.deepcopy(decorated)
                replayed = enrich_site_result(decorated)
                self.assertEqual(replayed, expected)
                self.assertEqual(replayed["status"], "error")
                self.assertEqual(replayed["findings"][0]["id"], "site.fetch.failed")
                self.assertEqual(decorated, before)

    def test_partial_empty_html_headers_do_not_skip_checks(self):
        url = "https://fixture.invalid/"
        raw = {"url": url, "page": {"status": "ok"},
               "capture": {"scope": "raw_html"}, "checks": {"has_title": False}}
        decorated = {**raw, "schema_version": "1.0", "tool_version": "0.2.0",
                     "target": {"kind": "site", "id": url}, "status": "ok", "findings": []}
        replayed = enrich_site_result(decorated)
        self.assertEqual(replayed, enrich_site_result(raw))
        self.assertEqual(replayed["status"], "partial")
        self.assertIn("site.meta.title.missing", [row["id"] for row in replayed["findings"]])

    def test_valid_empty_envelopes_preserve_original_evidence(self):
        for raw in (
            {"url": "https://fixture.invalid/", "page": {"status": "ok"},
             "capture": {"scope": "raw_response"}},
            {"url": "https://fixture.invalid/", "page": {"status": "unavailable"}},
        ):
            with self.subTest(raw=raw):
                saved = enrich_site_result(raw)
                self.assertEqual(saved["findings"], [])
                # A saved envelope may come from an older tool version.
                saved["tool_version"] = "0.1.0"
                before = copy.deepcopy(saved)
                self.assertEqual(enrich_site_result(saved), before)
                self.assertEqual(enrich_site_result(saved, retest_target_exact=False), before)

    def test_reprocessing_never_restores_suppressed_retest(self):
        raw = {"url": "https://fixture.invalid/", "page": {"status": "error"}}
        original = enrich_site_result(raw)
        before = copy.deepcopy(original)
        limited = enrich_site_result(original, retest_target_exact=False)
        self.assertNotIn("retest", limited["findings"][0]["action"])
        self.assertEqual(original, before)
        self.assertEqual(limited, enrich_site_result(raw, retest_target_exact=False))
        self.assertEqual(enrich_site_result(limited), limited)
        self.assertEqual(enrich_site_result(limited, retest_target_exact=False), limited)
