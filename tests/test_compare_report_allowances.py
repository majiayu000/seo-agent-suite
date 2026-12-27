"""Recorded collection allowances cannot be certified by a stale default ledger."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from test_cli_collector_limits import URL, invoke, offline_site
from seo_agent_suite.comparison_metadata import build_site_comparison_metadata, validate_site_comparison_metadata


def capture(html, *flags):
    with offline_site(html=html):
        code, report = invoke(["site-meta", URL, "--json", *flags])
    assert code == 0
    return report


def compare(before, after):
    with tempfile.TemporaryDirectory() as directory:
        paths = [Path(directory) / name for name in ("before.json", "after.json")]
        for path, report in zip(paths, (before, after)):
            path.write_text(json.dumps(report), encoding="utf-8")
        return invoke(["compare", *map(str, paths), "--json"])


class RecordedAllowanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.without_title = capture(b"<html></html>")
        cls.html = b"<html><title>A title</title></html>"
        cls.default = capture(cls.html)
        scope = cls.default["comparison"]["scope"]
        cls.default_policy = {**scope["limits"], "request_headers": scope["request_headers"]}

    def test_real_limits_contradict_default_ledger_even_if_page_completed(self):
        code, control = compare(self.without_title, self.default)
        self.assertEqual(code, 0)
        self.assertEqual(control["counts"]["resolved"], 1)
        for flags in (("--max-http-attempts", "50"), ("--max-http-body-bytes", "5000"),
                      ("--max-http-attempts", "50", "--max-http-body-bytes", "5000")):
            with self.subTest(flags=flags):
                limited = capture(self.html, *flags)
                self.assertEqual(limited["execution"]["limit_events"], [])
                self.assertFalse(limited["capture"]["body_truncated"])
                self.assertEqual(validate_site_comparison_metadata(limited), [])
                self.assertEqual(compare(self.without_title, limited)[0], 1)
                # Save the correct default ledger alongside a same-page limited capture.
                # The five observations agree; only the recorded invocation differs.
                limited["comparison"] = copy.deepcopy(self.default["comparison"])
                for before, after, side in ((self.without_title, limited, "after"),
                                            (limited, self.without_title, "before")):
                    code, result = compare(before, after)
                    self.assertEqual(code, 1, result["counts"])
                    self.assertEqual(result["status"], "incomparable")
                    self.assertEqual(result["changes"], [])
                    self.assertIsNone(result["counts"])
                    self.assertIn((side, "invalid_comparison_metadata"),
                                  [(r["input"], r["code"]) for r in result["reasons"]])

    def test_builder_cannot_certify_an_explicit_run_from_familiar_defaults(self):
        for execution in ({"limits": {"max_http_attempts": 8}}, {},
                          {"limits": {"future_allowance": 8}}, None):
            with self.subTest(execution=execution):
                record = {**self.default, "execution": execution}
                comparison = build_site_comparison_metadata(record, URL, self.default_policy)
                self.assertEqual(comparison["scope"]["configuration_status"], "unknown")
                self.assertIn("configuration_unverified", comparison["collection"]["reasons"])
                self.assertEqual(comparison["collection"]["completion"], "unknown")
                self.assertEqual(comparison["evaluations"], self.default["comparison"]["evaluations"])
                self.assertEqual(validate_site_comparison_metadata({**record, "comparison": comparison}), [])
