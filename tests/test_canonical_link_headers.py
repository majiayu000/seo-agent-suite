"""Only an HTTP Link's actual canonical relation warrants manual review."""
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


class CanonicalLinkHeaderTests(unittest.TestCase):
    def check_headers(self, headers, expected, *, html_canonical=True):
        body = '<title>Example</title>'
        if html_canonical:
            body += '<link rel="canonical" href="/article">'

        def fetch(target):
            if target == URL:
                return {"url": URL, "status": "ok", "http_status": 200,
                        "content_type": "text/html", "body_truncated": False,
                        "body": body, "link_headers": headers}
            return {"url": target, "status": "error", "http_status": 404,
                    "body": "", "body_truncated": False}

        with patch.object(load_script("site_meta_audit.py"), "fetch", side_effect=fetch), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["site-meta", URL, "--json"]), 0)
        report = json.loads(out.getvalue())
        self.assertEqual(report["page"]["link_headers"], headers)
        assessment = report["assessment"]["canonical"]
        self.assertIs(assessment["http_link_headers_need_review"], expected)
        self.assertEqual(assessment["status"], "unknown" if expected else "self" if html_canonical else "missing")
        self.assertEqual("site.assessment.canonical_unknown" in {f["id"] for f in report["findings"]}, expected)

    def test_noncanonical_relations_and_quoted_metadata(self):
        for field in ('</x>; rel="not-canonical"', '</x>; rel="https://example.invalid/rel/canonical"',
                      '</style>; rel=preload; title="notes; rel=canonical; next"',
                      '</a;rel=canonical;page>; rel=next',
                      '</x>; title="one, two; \\"quoted\\"; rel=canonical "; rel=next',
                      '</x>; rel=next; rel=canonical', '</x>; data-rel=canonical'):
            with self.subTest(field=field):
                self.check_headers([field], False)
        self.check_headers(['</x>; rel="not-canonical"'], False, html_canonical=False)

    def test_real_canonical_still_requires_review(self):
        for headers in (['</x>; rel=canonical'], ['</x>; REL = "alternate CANONICAL"'],
                        ['</x>; title="one, two; rel=next"; rel=canonical'],
                        ['</x>; rel=next, </y,a;b>; rel="CANONICAL"'],
                        ['</x>; rel=next', '</y>; rel="canonical"']):
            with self.subTest(headers=headers):
                self.check_headers(headers, True)
