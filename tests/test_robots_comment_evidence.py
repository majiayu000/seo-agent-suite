"""Comments in robots.txt must not hide measured crawler and sitemap evidence."""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from seo_agent_suite import cli


ORIGIN = "https://fixture.invalid/"
PAGE = ORIGIN + "entry"
MAP = ORIGIN + "maps/pages.xml"
RULES = "User-agent: *\nDisallow: /entry\nSitemap: " + MAP + "\n"


class RobotsCommentEvidenceTests(unittest.TestCase):
    def report(self, robots, media="text/plain"):
        site = cli.load_script("site_meta_audit.py")
        seen = []

        def fetch(url, **_):
            seen.append(url)
            status, content_type, body = {
                PAGE: (200, "text/html", "<title>Fixture</title>"),
                ORIGIN + "robots.txt": (200, media, robots),
                MAP: (200, "application/xml", "<urlset/>"),
            }.get(url, (404, "text/plain", ""))
            return {"url": url, "status": "ok" if status == 200 else "error",
                    "http_status": status, "content_type": content_type,
                    "content_encoding": None, "body_truncated": False, "body": body}

        with patch.object(site, "fetch", side_effect=fetch), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["site-meta", PAGE, "--json"]), 0)
        return json.loads(out.getvalue()), seen

    def test_html_marker_in_comment_preserves_both_observations(self):
        for robots in ("# Documentation mentions <HTML> tags\n" + RULES,
                       RULES.replace("Disallow: /entry", "Disallow: /entry # <html lang=en>")):
            with self.subTest(robots=robots):
                data, seen = self.report(robots)
                self.assertTrue(data["checks"]["has_robots_txt"])
                self.assertIs(data["assessment"]["crawl_access"]["Googlebot"]["allowed"], False)
                self.assertIn(MAP, seen)
                self.assertEqual(data["checks"]["sitemap_discovery"]["declaration_count"], 1)
                self.assertIn("site.crawl.sitemap.present", [row["id"] for row in data["findings"]])

    def test_real_html_and_html_media_remain_unavailable(self):
        for robots, media in (("<HTML><body>gone</body></HTML>\n" + RULES, "text/plain"),
                              ("<!-- #header --><HTML>gone</HTML>\n" + RULES, "text/plain"),
                              ("# <html>\n" + RULES, "text/html")):
            with self.subTest(media=media):
                data, seen = self.report(robots, media)
                self.assertFalse(data["checks"]["has_robots_txt"])
                self.assertIsNone(data["assessment"]["crawl_access"]["Googlebot"]["allowed"])
                self.assertNotIn(MAP, seen)
                self.assertIn("site.crawl.sitemap.unknown", [row["id"] for row in data["findings"]])
