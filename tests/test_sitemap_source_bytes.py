"""Offline byte-level sitemap evidence regressions; transport never leaves fixtures."""
from __future__ import annotations

import codecs
import io
import json
import socket
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from seo_agent_suite import cli, mcp_server

URL = "https://fixture.invalid/"
UTF8 = "application/xml; charset=utf-8"
XML = "application/xml"
LATIN1 = "application/xml; charset=iso-8859-1"
DOC = (b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
       b'<url><loc>https://fixture.invalid/{LOCATION}</loc></url></urlset>')
BAD = DOC.replace(b"{LOCATION}", b"\xff")
VALID = DOC.replace(b"{LOCATION}", b"\xef\xbf\xbd")
PASS = (True, True, 1, "pass")
INVALID = (False, False, 0, "unknown")
UNSUPPORTED = (False, None, 0, "unknown")


def declare(encoding, body):
    return b'<?xml version="1.0" encoding="' + encoding.encode("ascii") + b'"?>' + body


class CaptureMCP(dict):
    def __init__(self, *args, **kwargs):
        super().__init__()

    def tool(self):
        def register(f):
            self[f.__name__] = f
            return f
        return register


class SitemapSourceBytesTests(unittest.TestCase):
    def observe(self, payload, media, expected, *, cap=None, via="cli"):
        site = cli.load_script("site_meta_audit.py")
        http = site.public_http

        def transport(url, **options):
            if url == URL:
                body, content_type = b"<title>Home</title>", "text/html"
            elif url == URL + "robots.txt":
                body, content_type = b"User-agent: *\nAllow: /", "text/plain"
            elif url == URL + "sitemap.xml":
                body, content_type = payload, media
            else:
                self.fail("Unexpected fetch: " + url)
            return {"status": "ok", "url": url, "http_status": 200,
                    "content_type": content_type, "body": body[:options["max_body_bytes"]],
                    "collected_at": "2000-01-01T00:00:00Z", "redirects": [],
                    "x_robots_tag": [], "link_headers": []}

        # Exercise actual transport decoding and XML parsing, not an already
        # sanitized mock of fetch(). Socket functions must not be reached.
        original = http.fetch_public_url

        def bounded(url, **options):
            if cap is not None and url == URL + "sitemap.xml":
                options["max_body_bytes"] = cap
            return original(url, **options)

        with patch.object(http, "follow_public_http", side_effect=transport), \
                patch.object(site, "fetch_public_url", bounded), \
                patch.object(socket, "getaddrinfo", side_effect=AssertionError("network forbidden")), \
                patch.object(socket, "socket", side_effect=AssertionError("network forbidden")):
            if via == "cli":
                with redirect_stdout(io.StringIO()) as out:
                    code = cli.main(["site-meta", URL, "--json"])
                data = json.loads(out.getvalue())
            else:
                with patch.object(mcp_server, "_require_mcp", return_value=CaptureMCP):
                    data = json.loads(mcp_server.build_server()["site_meta"](URL))
                code = data["exit_code"]
        self.assertEqual(code, 0)
        item, = data["checks"]["sitemap_xml"]
        ev = item["sitemap_evidence"]
        row, = [r for r in data["findings"] if r["id"].startswith("site.crawl.sitemap.")]
        self.assertEqual((item["present"], ev["well_formed"], ev["loc_count"], row["status"]), expected)
        self.assertNotIn("body", item)
        self.assertNotIn("body_bytes", item)
        self.assertNotIn("body_bytes", data["page"])
        if expected == INVALID:
            self.assertIn("error", ev)
        if expected == UNSUPPORTED:
            self.assertEqual(ev["scope"], "unsupported_encoding")
        if row["status"] == "unknown":
            self.assertNotIn("action", row)

    def test_invalid_utf8_is_not_the_literal_replacement_character(self):
        with self.assertRaises(ElementTree.ParseError):
            ElementTree.fromstring(BAD)
        self.assertEqual(ElementTree.fromstring(VALID)[0][0].text, URL + "\ufffd")
        for via in ("cli", "mcp"):
            with self.subTest(via=via):
                self.observe(BAD, UTF8, INVALID, via=via)
                self.observe(VALID, UTF8, PASS, via=via)
        self.observe(BAD, XML, INVALID)

    def test_xml_declaration_and_transport_charset(self):
        for source, mime, want in (
            (BAD, LATIN1, PASS),
            (declare("iso-8859-1", BAD), XML, PASS),
            (declare("iso-8859-1", BAD), UTF8, INVALID),
            (declare("utf-8", BAD), LATIN1, PASS),
            (codecs.BOM_UTF8 + BAD, LATIN1, INVALID),
            (VALID.decode("utf-8").encode("utf-16"), UTF8, PASS),
        ):
            with self.subTest(source=source, mime=mime):
                self.observe(source, mime, want)

    def test_unknown_encoding_does_not_claim_well_formedness(self):
        self.observe(VALID, XML + "; charset=no-such-codec", UNSUPPORTED)
        self.observe(declare("no-such-codec", VALID), XML, UNSUPPORTED)
        self.observe(BAD, "application/gzip", UNSUPPORTED)

    def test_cutoff_inside_a_multibyte_character_is_not_malformed_xml(self):
        self.observe(VALID, UTF8, (True, None, 0, "pass"), cap=VALID.index(b"\xef") + 1)


if __name__ == "__main__":
    unittest.main()
