"""An absent or nonboolean crawl observation is not a definitive verdict."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from seo_agent_suite.report import enrich_site_result


class CrawlPresenceContractTests(unittest.TestCase):
    def test_crawl_presence_requires_boolean_observations(self):
        missing = object()
        for key, rule in (("has_robots_txt", "robots_txt"), ("has_sitemap_xml", "sitemap")):
            for value in (missing, None, 0, 1, "false", "true", [], {}, False, True):
                with self.subTest(key=key, value=value):
                    checks = {} if value is missing else {key: value}
                    raw = {"url": "https://example.invalid/", "page": {"status": "ok"}, "checks": checks}
                    row, = (f for f in enrich_site_result(raw)["findings"]
                            if f["id"].startswith("site.crawl." + rule + "."))
                    expected = "present" if value is True else "missing" if value is False else "unknown"
                    self.assertEqual(row["id"], "site.crawl." + rule + "." + expected)
                    if expected == "unknown":
                        self.assertEqual((row["status"], row["confidence"]), ("unknown", "hypothesis"))
                        self.assertNotIn("action", row)
                        self.assertEqual(row["evidence"], [{"kind": "json_pointer",
                                         "path": f"/checks/{key}" if key in checks else "/checks"}])

    def test_null_observation_retains_existing_diagnostic_pointers(self):
        raw = {"url": "https://example.invalid/", "page": {"status": "ok"}, "checks": {
            "has_sitemap_xml": None, "sitemap_xml": [{"http_status": None}],
            "sitemap_discovery": {"complete": False}}}
        row, = (f for f in enrich_site_result(raw)["findings"] if f["id"].startswith("site.crawl.sitemap."))
        self.assertEqual(row["id"], "site.crawl.sitemap.unknown")
        for path in ("/checks/sitemap_xml", "/checks/sitemap_discovery"):
            self.assertIn({"kind": "json_pointer", "path": path}, row["evidence"])
