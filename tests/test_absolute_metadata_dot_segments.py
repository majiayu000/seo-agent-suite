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

    def test_encoded_dot_canonical_does_not_conflict_with_self(self):
        for token in ("%2e%2E", ".%2e", "%2E."):
            href = "//example.com/staging/" + token + "/docs/"
            with self.subTest(token=token):
                r = self.report('<link rel="canonical" href="' + href + '"><link rel="canonical" href="/docs/">')
                self.assertEqual(r["canonicals"][0]["href"], href)
                self.assertEqual(r["assessment"]["canonical"]["targets"], [URL])
                self.assertEqual(r["assessment"]["canonical"]["status"], "self")

    def test_encoded_dot_base_and_link_preserve_unrelated_escapes(self):
        base = '<base href="/one/%2E%2e/dir//">'
        for href, target in [
            ("sub/%2e/../leaf?", "https://example.com/dir//leaf?"),
            ("sub/.%2E/a%2eb?keep=%2e#%2e", "https://example.com/dir//a%2eb?keep=%2e#%2e"),
            ("/%252e/%2F/%2e%2e./", "https://example.com/%252e/%2F/%2e%2e./"),
            ("#anchor", "https://example.com/dir//#anchor"),
        ]:
            with self.subTest(href=href):
                r = self.report(base + '<link rel="alternate" hreflang="fr" href="' + href + '">')
                self.assertEqual(r["hreflang"][0]["href"], href)
                self.assertEqual(r["hreflang"][0]["resolved_url"], target)
