"""Offline report-envelope regressions for incomplete sitemap discovery."""
from __future__ import annotations

import io
import json
import socket
import unittest
from contextlib import redirect_stdout
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from seo_agent_suite import cli, mcp_server

URL = "https://fixture.invalid/"
XML = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>'
HTML = ('<head><title>T</title><meta name="description" content="D">'
        '<link rel="canonical" href="/"><meta property="og:title" content="O">'
        '<script type="application/ld+json">{}</script></head><body><h1>H</h1></body>')

class CaptureMCP(dict):
    def __init__(self, *args, **kwargs):
        super().__init__()

    def tool(self):
        def register(f):
            self[f.__name__] = f
            return f
        return register

class SitemapCoverageTests(unittest.TestCase):
    def check_case(self, *, count=0, truncated=False, encoding=None, found=None,
                   miss=404, via="cli", want, complete, robots_missing=False,
                   robots_http=200, robots_type="text/plain"):
        site = cli.load_script("site_meta_audit.py")
        declared = [URL + f"map-{i}.xml" for i in range(count)]
        seen = []
        def fetch(url, **options):
            seen.append(url)
            body, http, media, enc, cut = "", miss, "text/plain", None, False
            if url == URL:
                body, http, media = HTML, 200, "text/html"
            elif url == URL + "robots.txt" and not robots_missing:
                body = "User-agent: *\nAllow: /\n" + "".join(f"Sitemap: {u}\n" for u in declared)
                http, media, enc, cut = robots_http, robots_type, encoding, truncated
            elif url == found:
                body, http, media = XML, 200, "application/xml"
            return {"url": url, "status": "ok" if http in (200, 206) else "error", "http_status": http,
                    "content_type": media, "content_encoding": enc, "body_truncated": cut,
                    "x_robots_tag": [], "link_headers": [], "body": body}
        with patch.object(site, "fetch", fetch), patch.object(socket, "getaddrinfo", side_effect=AssertionError), \
                patch.object(socket, "socket", side_effect=AssertionError):
            if via == "cli":
                with redirect_stdout(io.StringIO()) as buf:
                    code = cli.main(["site-meta", URL, "--json"])
                data = json.loads(buf.getvalue())
            else:
                with patch.object(mcp_server, "_require_mcp", return_value=CaptureMCP):
                    data = json.loads(mcp_server.build_server()["site_meta"](URL))
                code = data["exit_code"]
        self.assertEqual(code, 0)
        discovery = data["checks"]["sitemap_discovery"]
        self.assertIs(discovery["complete"], complete)
        self.assertEqual(discovery["checked_count"], len(seen) - 2)
        if count > 10:
            self.assertGreater(discovery["omitted_count"], 0)
            self.assertNotIn(declared[10], seen)
        sel = [r for r in data["findings"] if r["id"].startswith("site.crawl.sitemap.")]
        self.assertEqual(len(sel), 1)
        row = sel[0]
        self.assertEqual(row["id"], "site.crawl.sitemap." + want)
        self.assertEqual(row["status"], {"missing": "fail", "present": "pass", "unknown": "unknown"}[want])
        if want == "unknown":
            self.assertNotIn("action", row)
        if not complete and want == "unknown":
            self.assertEqual(row["confidence"], "hypothesis")
            self.assertIn({"kind": "json_pointer", "path": "/checks/sitemap_discovery"}, row["evidence"])
        if robots_missing:
            self.assertIn("site.crawl.robots_txt.missing", [r["id"] for r in data["findings"]])

    def test_unvisited_declaration_after_ten_404s(self):
        self.check_case(count=11, found=URL + "map-10.xml", want="unknown", complete=False)

    def test_mcp_preserves_uncertainty(self):
        self.check_case(count=11, found=URL + "map-10.xml", via="mcp", want="unknown", complete=False)

    def test_truncated_robots_can_hide_declarations(self):
        self.check_case(truncated=True, want="unknown", complete=False)

    def test_encoded_robots_can_hide_declarations(self):
        self.check_case(encoding="gzip", want="unknown", complete=False)

    def test_present_remains_present_even_when_later_candidates_omitted(self):
        self.check_case(count=11, found=URL + "map-2.xml", want="present", complete=False)

    def test_unavailable_robots_can_hide_nonstandard_sitemap(self):
        for code in (None, 403, 503, 206):
            with self.subTest(code=code):
                self.check_case(robots_http=code, want="unknown", complete=False)

    def test_rejected_html_robots_cannot_establish_sitemap_absence(self):
        self.check_case(robots_type="text/html", want="unknown", complete=False)

    def test_fallback_sitemap_found_despite_unavailable_robots(self):
        self.check_case(robots_http=503, found=URL + "sitemap.xml", want="present", complete=False)

    def test_unavailable_robots_with_mcp(self):
        self.check_case(robots_http=503, via="mcp", want="unknown", complete=False)

    def test_complete_explicit_gone_and_missing_robots(self):
        for code in (404, 410):
            with self.subTest(code=code):
                self.check_case(robots_missing=True, miss=code, want="missing", complete=True)

    def test_complete_nondefinitive_candidate_status(self):
        self.check_case(miss=403, want="unknown", complete=True)
