"""Registry version evidence must come from the manifests eligible for that query."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite.cli import main
from seo_agent_suite.paths import load_script


class NpmVersionAttributionTests(unittest.TestCase):
    def audit(self, packages, *options):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for directory, manifest in packages:
                path = root / directory
                path.mkdir()
                (path / "package.json").write_text(json.dumps({"name": "demo", **manifest}), encoding="utf-8")

            calls = []
            def run(args, **kwargs):
                if args[0] == "npm":
                    calls.append(args)
                    return {"status": "ok", "stdout": json.dumps({"name": args[-1], "version": "2.0.0"})}
                return {"status": "skipped"}

            out = io.StringIO()
            with patch.object(load_script("repo_seo_baseline.py"), "run_cmd", side_effect=run), redirect_stdout(out):
                code = main(["repo-baseline", "--root", str(root), "--json", *options])
            self.assertEqual(code, 0)
            return json.loads(out.getvalue())["registry"]["npm"], len(calls)

    def test_publish_access_controls_automatic_queries_and_version_sources(self):
        name = "@example/demo"
        public = ("public", {"name": name, "version": "2.0.0", "publishConfig": {"access": "public"}})
        for access in ("restricted", "private", "unknown", False, []):
            with self.subTest(access=access):
                hidden = ("hidden", {"name": name, "version": "1.0.0", "publishConfig": {"access": access}})
                self.assertEqual(self.audit([hidden]), ({}, 0))
                rows, calls = self.audit([hidden], "--npm", name)
                self.assertEqual((calls, rows[name]["local_version"]), (1, "1.0.0"))
                for options in ((), ("--npm", name)):
                    rows, calls = self.audit([hidden, public], *options)
                    self.assertEqual((calls, rows[name]["local_version"]), (1, "2.0.0"))
                    self.assertIs(rows[name]["version_matches"], True)
        for config in ({}, {"access": None}, {"access": "public"}):
            with self.subTest(config=config):
                rows, calls = self.audit([("package", {"name": name, "version": "2.0.0", "publishConfig": config})])
                self.assertEqual((calls, rows[name]["local_version"]), (1, "2.0.0"))

    def test_public_registry_endpoint_spellings_are_eligible(self):
        for registry in ("https://registry.npmjs.org/", "https://REGISTRY.NPMJS.ORG",
                         "https://registry.npmjs.org:443/", "HTTPS://Registry.Npmjs.Org:0443/"):
            with self.subTest(registry=registry):
                rows, calls = self.audit([("package", {
                    "version": "2.0.0", "publishConfig": {"registry": registry},
                })])
                self.assertEqual(calls, 1)
                self.assertIs(rows["demo"]["version_matches"], True)

        # Same-name manifests at equivalent endpoints participate in ambiguity.
        rows, calls = self.audit([
            ("one", {"version": "2.0.0"}),
            ("two", {"version": "1.0.0", "publishConfig": {"registry": "https://REGISTRY.NPMJS.ORG:443/"}}),
        ])
        self.assertEqual(calls, 1)
        self.assertIsNone(rows["demo"]["local_version"])
        self.assertNotIn("version_matches", rows["demo"])

    def test_other_registry_endpoints_are_still_excluded(self):
        for registry in ("http://registry.npmjs.org", "https://registry.npmjs.org:8443/",
                         "https://registry.npmjs.org/project", "https://registry.npmjs.org/?project=one",
                         "https://registry.npmjs.org.example/", "https://user@registry.npmjs.org/",
                         "https://registry.npmjs.org:bad/", 7):
            with self.subTest(registry=registry):
                self.assertEqual(self.audit([("package", {
                    "version": "2.0.0", "publishConfig": {"registry": registry},
                })]), ({}, 0))

    def test_malformed_private_declarations_are_not_publication_evidence(self):
        for value in ("true", "false", 1, 0, [], {}, None):
            with self.subTest(value=value):
                ambiguous = [("package", {"version": "1.0.0", "private": value})]
                self.assertEqual(self.audit(ambiguous), ({}, 0))
                rows, calls = self.audit(ambiguous, "--npm", "demo")
                self.assertEqual((calls, rows["demo"]["local_version"]), (1, "1.0.0"))
                rows, calls = self.audit(ambiguous + [("public", {"version": "2.0.0", "private": False})])
                self.assertEqual((calls, rows["demo"]["local_version"]), (1, "2.0.0"))
                self.assertIs(rows["demo"]["version_matches"], True)

    def test_ineligible_versions_cannot_win_by_path_order(self):
        for hidden in ({"private": True}, {"publishConfig": {"registry": "https://other.invalid/"}}):
            for version, matches in (("2.0.0", True), ("3.0.0", False)):
                for options in ((), ("--npm", "demo")):
                    with self.subTest(hidden=hidden, version=version, options=options):
                        rows, calls = self.audit([
                            ("a-example", {**hidden, "version": "1.0.0" if matches else "2.0.0"}),
                            ("z-public", {"version": version}),
                        ], *options)
                        self.assertEqual(calls, 1)
                        self.assertEqual(rows["demo"]["local_version"], version)
                        self.assertIs(rows["demo"]["version_matches"], matches)

    def test_only_unambiguous_public_versions_are_compared(self):
        for second in ({"version": "1.0.0"}, {}, {"version": ["2.0.0"]}, {"version": "2.0.0"}):
            with self.subTest(second=second):
                rows, calls = self.audit([("one", {"version": "2.0.0"}), ("two", second)])
                self.assertEqual(calls, 1)
                row = rows["demo"]
                self.assertEqual(row["published_version"], "2.0.0")
                if second == {"version": "2.0.0"}:
                    self.assertEqual(row["local_version"], "2.0.0")
                    self.assertIs(row["version_matches"], True)
                else:
                    self.assertIsNone(row["local_version"])
                    self.assertNotIn("version_matches", row)

    def test_explicit_queries_preserve_single_private_version_and_unknown_without_a_manifest(self):
        fixture = [("private", {"version": "2.0.0", "private": True})]
        self.assertEqual(self.audit(fixture), ({}, 0))
        rows, calls = self.audit(fixture, "--npm", "demo")
        self.assertEqual(calls, 1)
        self.assertEqual(rows["demo"]["local_version"], "2.0.0")
        rows, calls = self.audit([], "--npm", "demo")
        self.assertEqual(calls, 1)
        self.assertIsNone(rows["demo"]["local_version"])
        self.assertNotIn("version_matches", rows["demo"])


if __name__ == "__main__":
    unittest.main()
