"""Raw HTML link presence and Google canonical eligibility are different signals."""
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
from seo_agent_suite.paths import load_script

URL = "https://example.invalid/article"
SELF = '<link rel="canonical" href="/article">'
OTHER = '<link rel="canonical" href="/other">'


class GoogleCanonicalQualifierTests(unittest.TestCase):
    def report(self, links, *, headers=(), truncated=False):
        site = load_script("site_meta_audit.py")

        def fetch(target):
            if target == URL:
                return {"url": target, "status": "ok", "http_status": 200,
                        "content_type": "text/html", "body_truncated": truncated,
                        "link_headers": list(headers), "body": f"<head>{links}</head><body>Page</body>"}
            return {"url": target, "status": "error", "http_status": 404, "body": ""}

        with patch.object(site, "fetch", side_effect=fetch), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["site-meta", URL, "--json"]), 0)
        return json.loads(out.getvalue())

    def test_padding_is_not_part_of_the_resolved_html_target(self):
        for raw in (" /article ", "\t/article\r\n", " https://example.invalid/article\f"):
            with self.subTest(raw=raw):
                report = self.report(f'<link rel="canonical" href="{raw}">')
                self.assertEqual(report["canonical"], raw)
                self.assertEqual(report["canonicals"][0]["href"], raw)
                self.assertEqual(report["canonicals"][0]["resolved_url"], URL)
                self.assertEqual(report["assessment"]["canonical"]["status"], "self")

    def test_blank_target_stays_unresolved_instead_of_using_page_or_base(self):
        for raw in ("", " ", "\t\r\n\f"):
            with self.subTest(raw=raw):
                report = self.report(f'<base href="/docs/"><link rel="canonical" href="{raw}">')
                self.assertIs(report["checks"]["has_canonical"], bool(raw))
                self.assertEqual(report["canonicals"][0]["href"], raw)
                self.assertIsNone(report["canonicals"][0]["resolved_url"])
                self.assertEqual(report["assessment"]["canonical"]["status"], "invalid")
                self.assertEqual(report["assessment"]["canonical"]["targets"], [])

    def test_base_and_hreflang_use_the_same_resolution_without_stripping_path_data(self):
        report = self.report('<base href=" /docs/ "><link rel="canonical" href="?v=1 ">'
                             '<link rel="alternate" hreflang="fr" href=" fr/ ">'
                             '<link rel="alternate" hreflang="de" href="de%20">')
        self.assertEqual(report["assessment"]["canonical"]["targets"], ["https://example.invalid/docs/?v=1"])
        self.assertEqual([item["resolved_url"] for item in report["hreflang"]],
                         ["https://example.invalid/docs/fr/", "https://example.invalid/docs/de%20"])
        for raw in ("/two words", "/article\u00a0"):
            with self.subTest(raw=raw):
                report = self.report(f'<link rel="canonical" href="{raw}">')
                self.assertEqual(report["assessment"]["canonical"]["status"], "invalid")

    def test_alternate_attributes_keep_raw_presence_but_supply_no_google_target(self):
        for attr in ('hreflang="fr"', 'LANG="en"', 'media="print"', 'type="text/html"', 'media=""'):
            with self.subTest(attr=attr):
                report = self.report(f'<link rel="canonical" {attr} href="/article">')
                info = report["assessment"]["canonical"]
                self.assertEqual(info["status"], "missing")
                self.assertEqual(info["targets"], [])
                self.assertEqual(info["ignored_alternate_indexes"], [0])
                self.assertEqual(info["declaration_count"], 1)
                self.assertTrue(report["checks"]["has_canonical"])
                self.assertEqual(report["canonicals"][0]["resolved_url"], URL)
                ids = {f["id"] for f in report["findings"]}
                self.assertIn("site.meta.canonical.present", ids)
                self.assertIn("site.assessment.canonical_alternate_attributes", ids)

    def test_ignored_targets_do_not_create_or_mask_real_conflicts(self):
        alternate = '<link rel="canonical" hreflang="fr" href="/translated">'
        for links, status, indexes in ((SELF + alternate, "self", [1]),
                                       (alternate + OTHER, "other", [0]),
                                       (SELF + alternate + OTHER, "conflicting", [1])):
            with self.subTest(links=links):
                report = self.report(links)
                info = report["assessment"]["canonical"]
                self.assertEqual(info["status"], status)
                self.assertEqual(info["ignored_alternate_indexes"], indexes)
                self.assertNotIn("https://example.invalid/translated", info["targets"])
                ids = {f["id"] for f in report["findings"]}
                self.assertEqual("site.assessment.canonical_conflicting" in ids, status == "conflicting")

    def test_ignored_tag_does_not_resolve_header_or_incomplete_capture(self):
        tag = '<link rel="canonical" media="print" href="/print">'
        for options in ({"headers": ('</other>; rel="canonical"',)}, {"truncated": True}):
            with self.subTest(options=options):
                info = self.report(tag, **options)["assessment"]["canonical"]
                self.assertEqual(info["status"], "unknown")
                self.assertEqual(info["targets"], [])

    def test_unrelated_attributes_and_separate_alternate_are_unchanged(self):
        report = self.report('<link rel="alternate" hreflang="fr" href="/fr">'
                             '<link rel="canonical" data-lang="fr" href="/article">')
        info = report["assessment"]["canonical"]
        self.assertEqual(info["status"], "self")
        self.assertEqual(info["ignored_alternate_indexes"], [])
        self.assertEqual(report["hreflang"][0]["href"], "/fr")
        self.assertNotIn("site.assessment.canonical_alternate_attributes", {f["id"] for f in report["findings"]})
