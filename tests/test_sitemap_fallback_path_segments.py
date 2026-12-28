"""Offline regression: empty segments and semicolon parameters name distinct sitemap resources."""
import io
import json
import socket
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from seo_agent_suite import cli, mcp_server
from seo_agent_suite.paths import load_script

SITE = "https://fixture.invalid"

class Capture(dict):
    def __init__(self, *_args, **_kwargs):
        super().__init__()
    def tool(self):
        def register(func):
            self[func.__name__] = func
            return func
        return register

class SitemapFallbackPathTests(unittest.TestCase):
    def test_distinct_paths_do_not_prove_presence_or_absence_for_each_other(self):
        site = load_script("site_meta_audit.py")
        for via in ("cli", "mcp"):
            for page, exact, stripped in (
                    ("/docs//guide.html", "/docs//sitemap.xml", "/docs/sitemap.xml"),
                    ("/docs//", "/docs//sitemap.xml", "/docs/sitemap.xml"),
                    ("/docs;v=2", "/docs;v=2/sitemap.xml", "/docs/sitemap.xml"),
                    ("/docs;v=2?lang=en", "/docs;v=2/sitemap.xml", "/docs/sitemap.xml")):
                for available, expected in ((exact, "pass"), (stripped, "fail")):
                    seen = []
                    def fetch(url, **_options):
                        seen.append(url)
                        code, media, body = 404, "text/plain", ""
                        if url == SITE + page:
                            code, media, body = 200, "text/html", "<title>Guide</title>"
                        elif url == SITE + "/robots.txt":
                            code, media, body = 200, "text/plain", "User-agent: *\nAllow: /\n"
                        elif url == SITE + available:
                            code, media, body = 200, "application/xml", '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>'
                        return dict(status="ok" if code == 200 else "error", http_status=code, url=url,
                                    content_type=media, body=body, body_truncated=False, link_headers=[], x_robots_tag=[])
                    with self.subTest(via=via, page=page, available=available), \
                            patch.object(site, "fetch", fetch), \
                            patch.object(socket, "getaddrinfo", side_effect=AssertionError("network forbidden")), \
                            patch.object(socket, "socket", side_effect=AssertionError("network forbidden")):
                        if via == "cli":
                            with redirect_stdout(io.StringIO()) as out:
                                self.assertEqual(cli.main(["site-meta", SITE + page, "--json"]), 0)
                            data = json.loads(out.getvalue())
                        else:
                            with patch.object(mcp_server, "_require_mcp", return_value=Capture):
                                data = json.loads(mcp_server.build_server()["site_meta"](SITE + page))
                            self.assertEqual(data["exit_code"], 0)
                        row, = [f for f in data["findings"] if f["id"].startswith("site.crawl.sitemap.")]
                        self.assertEqual(row["status"], expected)
                        self.assertTrue(data["checks"]["sitemap_discovery"]["complete"])
                        self.assertIn(SITE + exact, seen)
                        self.assertNotIn(SITE + stripped, seen)
