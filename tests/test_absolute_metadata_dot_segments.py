"""A fully qualified or network-path reference still undergoes dot segment removal."""
import unittest
from test_cli_collector_limits import URL, invoke, offline_site


class AbsoluteMetadataDotSegmentTests(unittest.TestCase):
    def report(self, links):
        with offline_site(html=("<head>" + links + "</head>").encode()):
            code, report = invoke(["site-meta", URL, "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(report["comparison"]["collection"]["completion"], "complete")
        return report

    def test_equivalent_absolute_canonical_is_self(self):
        absolute = '<link rel="canonical" href="https://example.com/staging/../docs/">'
        rooted = '<link rel="canonical" href="/docs/">'
        for html in [absolute, absolute + rooted, rooted]:
            with self.subTest(html=html):
                r = self.report(html)
                self.assertTrue(r["checks"]["has_canonical"])
                self.assertEqual(r["assessment"]["canonical"]["status"], "self")
                self.assertEqual(r["assessment"]["canonical"]["targets"], [URL])
                ids = {row["id"] for row in r["findings"]}
                self.assertTrue(ids.isdisjoint({"site.assessment.canonical_other", "site.assessment.canonical_conflicting"}))

    def test_alternate_resolves_path_and_preserves_raw_href(self):
        for uri, expected in [
            ("https://example.com/staging/../docs/", URL),
            ("//example.com/a/../fr/", "https://example.com/fr/"),
            ("https://else.invalid/a//../b?keep=/x/../y#frag", "https://else.invalid/a/b?keep=/x/../y#frag"),
            ("//else.invalid/../../b//.", "https://else.invalid/b//"),
            ("https://else.invalid/one/%2F/../?", "https://else.invalid/one/?"),
            ("//else.invalid/no-change//a?x=/../#part", "https://else.invalid/no-change//a?x=/../#part"),
        ]:
            with self.subTest(uri=uri):
                r = self.report('<link rel="alternate" hreflang="fr" href="' + uri + '">')
                row, = r["hreflang"]
                self.assertEqual(row["href"], uri)
                self.assertEqual(row["resolved_url"], expected)
