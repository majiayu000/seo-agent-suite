"""Repository crawl-resource evidence must describe the homepage reached."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from seo_agent_suite import cli


class HomepageRedirectScopeTests(unittest.TestCase):
    def audit(self, requested, final, *, present=(), page_status=200):
        repo = cli.load_script("repo_seo_baseline.py")
        seen = []

        def response(url, timeout, **kwargs):
            seen.append(url)
            code, body, location = 404, b"", None
            if url == requested and requested != final:
                code, location = 301, final
            elif url == final:
                code, body = page_status, b"page"
            elif url in present:
                code = 200
                body = b"<urlset/>" if url.endswith(".xml") else b"User-agent: *\n"
            return {"http_status": code, "location": location, "body": body,
                    "sample_bytes": len(body), "content_type": "text/plain"}

        with tempfile.TemporaryDirectory() as root, redirect_stdout(io.StringIO()) as output, \
                patch.object(repo, "run_cmd", return_value={"status": "skipped"}), \
                patch.object(repo.public_http, "request_public_url_once", side_effect=response):
            code = cli.main(["repo-baseline", "--root", root, "--homepage", requested, "--json"])
        report = json.loads(output.getvalue())
        self.assertEqual(list(report["site"]), [requested])
        self.assertEqual(report["site"][requested]["homepage"]["url"], final)
        return code, report["site"][requested], report["errors"], seen

    def test_redirect_to_project_uses_destination_origin_and_directory(self):
        for requested in ("https://old.example/start", "https://docs.example/old/start",
                          "https://github.com/acme/release"):
            with self.subTest(requested=requested):
                final = "https://docs.example/guide/project/"
                present = ("https://docs.example/robots.txt", final + "sitemap.xml")
                code, site, errors, seen = self.audit(requested, final, present=present)
                self.assertEqual((code, errors), (0, []))
                self.assertEqual((site["robots"]["url"], site["sitemap"]["url"]), present)
                self.assertEqual(seen[:2], [requested, final])
                self.assertTrue(all(url.startswith("https://docs.example/") for url in seen[2:]))

    def test_destination_failure_cannot_be_hidden_by_original_resources(self):
        requested, final = "https://old.example/start", "https://new.example/guide/"
        code, _, errors, _ = self.audit(requested, final, present=[
            "https://old.example/robots.txt", "https://old.example/sitemap.xml"])
        self.assertEqual(code, 1)
        self.assertEqual([(e["resource"], e["url"], e["retest_homepage"]) for e in errors],
                         [("sitemap", "https://new.example/sitemap.xml", requested)])

    def test_redirect_to_source_host_skips_platform_resources(self):
        requested, final = "https://project.example/start", "https://github.com/acme/repo"
        code, site, errors, seen = self.audit(requested, final)
        self.assertEqual((code, errors, seen), (0, [], [requested, final]))
        self.assertEqual([site[k]["status"] for k in ("robots", "sitemap")], ["skipped", "skipped"])

    def test_failure_does_not_select_an_unconfirmed_destination(self):
        requested, final = "https://old.example/start", "https://new.example/failed"
        code, site, _, seen = self.audit(requested, final, page_status=503)
        self.assertEqual(code, 1)
        self.assertEqual(site["homepage"]["http_status"], 503)
        self.assertIn("https://old.example/robots.txt", seen)
        self.assertNotIn("https://new.example/robots.txt", seen)


if __name__ == "__main__":
    unittest.main()
