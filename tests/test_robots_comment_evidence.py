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

    def test_leading_utf8_signature_preserves_first_line_sitemap_and_comments(self):
        for first_line in ("Sitemap: " + MAP, "Sitemap: " + MAP + " # docs mention <HTML>",
                           "# <HTML> is only a comment\nSitemap: " + MAP):
            text = first_line + "\nUser-agent: *\nDisallow: /entry\n"
            with self.subTest(first_line=first_line):
                plain, plain_seen = self.report(text)
                signed, signed_seen = self.report("\ufeff" + text)
                self.assertIn(MAP, signed_seen)
                self.assertEqual(signed_seen, plain_seen)
                self.assertTrue(signed["checks"]["has_robots_txt"])
                self.assertEqual(signed["checks"]["sitemap_discovery"], plain["checks"]["sitemap_discovery"])
                self.assertEqual(signed["checks"]["sitemap_discovery"]["declaration_count"], 1)
                self.assertIs(signed["assessment"]["crawl_access"]["Googlebot"]["allowed"], False)
                self.assertIn("site.crawl.sitemap.present", [row["id"] for row in signed["findings"]])

    def test_mark_inside_file_does_not_promote_a_sitemap_field(self):
        data, seen = self.report("User-agent: *\n\ufeffSitemap: " + MAP + "\n")
        self.assertNotIn(MAP, seen)
        self.assertEqual(data["checks"]["sitemap_discovery"]["declaration_count"], 0)

    def test_unicode_separators_in_comments_do_not_create_directives(self):
        for char in ("\u0085", "\u2028", "\u2029", "\v", "\f", "\x1c", "\x1d", "\x1e"):
            with self.subTest(separator=ascii(char)):
                robots = "User-agent: *\n# sample" + char + "Disallow: /entry" + char + "Sitemap: " + MAP
                data, seen = self.report(robots)
                self.assertTrue(data["checks"]["has_robots_txt"])
                self.assertIs(data["assessment"]["crawl_access"]["Googlebot"]["allowed"], True)
                self.assertEqual(data["checks"]["sitemap_discovery"]["declaration_count"], 0)
                self.assertNotIn(MAP, seen)

    def test_unicode_separators_do_not_end_comments_during_html_sniff(self):
        for eol in ("\n", "\r", "\r\n"):
            with self.subTest(eol=ascii(eol)):
                robots = eol.join(("User-agent: *", "# sample\u2028<html>", "Disallow: /entry", "Sitemap: " + MAP))
                data, seen = self.report(robots)
                self.assertTrue(data["checks"]["has_robots_txt"])
                rule = data["assessment"]["crawl_access"]["Googlebot"]["matched_rule"]
                self.assertEqual(rule["line"], 3)
                self.assertEqual(data["checks"]["sitemap_discovery"]["declaration_count"], 1)
                self.assertIn(MAP, seen)

    def test_html_doctype_without_html_start_tag_is_unavailable(self):
        # A fallback page may display sample rules; none are site declarations.
        for doctype in ("<!doctype html>", "<!DoCtYpE\nHTML SYSTEM 'about:legacy-compat'>"):
            with self.subTest(doctype=doctype):
                report, seen = self.report(doctype + "<title>Not found</title><pre>\n" + RULES + "</pre>")
                self.assertFalse(report["checks"]["has_robots_txt"])
                self.assertTrue(all(row["allowed"] is None for row in report["assessment"]["crawl_access"].values()))
                self.assertFalse(report["checks"]["sitemap_discovery"]["complete"])
                self.assertEqual(report["checks"]["sitemap_discovery"]["declaration_count"], 0)
                self.assertNotIn(MAP, seen)
                self.assertIn("site.crawl.robots_txt.unknown", [row["id"] for row in report["findings"]])

    def test_doctype_mention_in_a_robots_comment_is_not_a_document(self):
        report, seen = self.report("# Example: <!DOCTYPE html>\n" + RULES)
        self.assertTrue(report["checks"]["has_robots_txt"])
        self.assertIs(report["assessment"]["crawl_access"]["Googlebot"]["allowed"], False)
        self.assertIn(MAP, seen)

    def test_real_html_and_html_media_remain_unavailable(self):
        for robots, media in (("<HTML><body>gone</body></HTML>\n" + RULES, "text/plain"),
                              ("\ufeff<HTML>gone</HTML>\n" + RULES, "text/plain"),
                              ("<!-- #header --><HTML>gone</HTML>\n" + RULES, "text/plain"),
                              ("# <html>\n" + RULES, "text/html")):
            with self.subTest(media=media):
                data, seen = self.report(robots, media)
                self.assertFalse(data["checks"]["has_robots_txt"])
                self.assertIsNone(data["assessment"]["crawl_access"]["Googlebot"]["allowed"])
                self.assertNotIn(MAP, seen)
                self.assertIn("site.crawl.sitemap.unknown", [row["id"] for row in data["findings"]])
