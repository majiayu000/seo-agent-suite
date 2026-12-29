"""Offline sitemap counters describe sitemap entry locations, not extension URLs."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli
from seo_agent_suite.paths import load_script

site = load_script("site_meta_audit.py")
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
URL = "https://example.invalid/"


class SitemapEntryLocationTests(unittest.TestCase):
    def observe(self, xml, *, truncated=False):
        def response(url, **_options):
            if url == URL:
                body, media = "<title>Home</title>", "text/html"
            elif url == URL + "robots.txt":
                body, media = "User-agent: *\nAllow: /", "text/plain"
            elif url == URL + "sitemap.xml":
                body, media = xml, "application/xml"
            else:
                self.fail("Unexpected fetch: " + url)
            return {"status": "ok", "http_status": 200, "url": url, "body": body,
                    "body_truncated": truncated and url.endswith("sitemap.xml"), "content_type": media}

        with patch.object(site, "fetch", side_effect=response), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["site-meta", URL, "--json"]), 0)
        return json.loads(out.getvalue())["checks"]["sitemap_xml"][0]

    def test_xml_response_boundaries_are_not_repaired_before_validation(self):
        root = f'<urlset xmlns="{NS}"/>'
        declaration = '<?xml version="1.0"?>'
        for xml in ("\n" + declaration + root, "\u00a0" + root, root + "\u00a0", root + "\x0b"):
            with self.subTest(xml=xml):
                result = self.observe(xml)
                self.assertFalse(result["present"])
                self.assertFalse(result["sitemap_evidence"]["well_formed"])
                self.assertIn("error", result["sitemap_evidence"])

    def test_legal_xml_boundary_whitespace_and_signature_still_parse(self):
        root = f'<urlset xmlns="{NS}"/>'
        for xml in (" \t\r\n" + root + "\n", '<?xml version="1.0"?>\n' + root,
                    '\ufeff<?xml version="1.0"?>' + root):
            with self.subTest(xml=xml):
                result = self.observe(xml)
                self.assertTrue(result["present"])
                self.assertTrue(result["sitemap_evidence"]["well_formed"])

    def test_sitemap_locations_need_a_host_and_parseable_port(self):
        locations = ["https://:443/path", "http://@/path", "https://example.invalid:oops/path",
                     "https://example.invalid:65536/path", "/relative", "https://example.invalid:8443/path",
                     "http://[2001:db8::1]/path", "https://example.invalid/path"]
        for root, entry in (("urlset", "url"), ("sitemapindex", "sitemap")):
            with self.subTest(root=root):
                xml = (f'<{root} xmlns="{NS}">' + ''.join(
                    f'<{entry}><loc>{loc}</loc></{entry}>' for loc in locations) + f'</{root}>')
                item = self.observe(xml)
                ev = item["sitemap_evidence"]
                self.assertTrue(item["present"])
                self.assertTrue(ev["well_formed"])
                self.assertEqual((ev["loc_count"], ev["non_absolute_loc_count"]), (8, 5))

    def test_valid_image_sitemap_reports_one_page_location(self):
        xml = (f'<urlset xmlns="{NS}" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">'
               '<url><loc>https://example.invalid/gallery</loc>'
               '<image:image><image:loc>https://example.invalid/a.jpg</image:loc></image:image>'
               '<image:image><image:loc>https://example.invalid/b.jpg</image:loc></image:image>'
               '</url></urlset>')
        ev = self.observe(xml)["sitemap_evidence"]
        self.assertEqual((ev["loc_count"], ev["non_absolute_loc_count"]), (1, 0))

    def test_image_locations_and_foreign_entry_wrappers_do_not_count_as_pages(self):
        xml = (f'<urlset xmlns="{NS}" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">'
               '<url><loc>https://example.invalid/page</loc><image:image>'
               '<image:loc>https://example.invalid/image.png</image:loc></image:image></url>'
               '<image:url><loc>/not-an-entry</loc></image:url><loc>/orphan</loc></urlset>')
        item = self.observe(xml)
        ev = item["sitemap_evidence"]
        self.assertTrue(item["present"])
        self.assertTrue(ev["well_formed"])
        self.assertEqual((ev["loc_count"], ev["non_absolute_loc_count"]), (1, 0))

    def test_sitemap_index_locations_require_matching_parent_and_namespace(self):
        xml = (f'<s:sitemapindex xmlns:s="{NS}" xmlns:x="urn:extension">'
               '<s:sitemap><s:loc>/relative.xml</s:loc><x:loc>/ignored.xml</x:loc></s:sitemap>'
               '<s:url><s:loc>/page</s:loc></s:url></s:sitemapindex>')
        ev = self.observe(xml)["sitemap_evidence"]
        self.assertEqual((ev["loc_count"], ev["non_absolute_loc_count"]), (1, 1))

    def test_namespace_less_partial_sample_counts_only_closed_entry_locations(self):
        xml = ('<urlset><url><loc>https://example.invalid/one</loc></url>'
               '<url><extra><loc>/nested</loc></extra><loc>https://example.invalid/unfinished')
        ev = self.observe(xml, truncated=True)["sitemap_evidence"]
        self.assertEqual(ev["scope"], "sample")
        self.assertIsNone(ev["well_formed"])
        self.assertEqual((ev["loc_count"], ev["non_absolute_loc_count"]), (1, 0))

    def test_foreign_root_has_no_sitemap_entry_locations(self):
        xml = '<urlset xmlns="urn:extension"><url><loc>/unrelated</loc></url></urlset>'
        item = self.observe(xml)
        self.assertFalse(item["present"])
        ev = item["sitemap_evidence"]
        self.assertEqual((ev["loc_count"], ev["non_absolute_loc_count"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
