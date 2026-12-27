"""Installed tools inside Python virtual environments do not belong to the audited project."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

SUITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUITE / "src"))
from seo_agent_suite import cli


class VirtualEnvironmentScopeTests(unittest.TestCase):
    def package(self, directory, name, version="1.0.0"):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "package.json").write_text(
            json.dumps({"name": name, "version": version, "homepage": f"https://{name}.invalid/"}),
            encoding="utf-8",
        )

    def baseline(self, root, *opts):
        repo = cli.load_script("repo_seo_baseline.py")
        npm, sites = [], []

        def command(args, **kwargs):
            if args[0] == "npm":
                npm.append(args[-1])
                return {"status": "ok", "stdout": json.dumps({"name": args[-1], "version": "1.0.0"})}
            return {"status": "skipped"}

        def check_site(url):
            sites.append(url)
            return {"homepage": {"status": "ok", "url": url}}

        with patch.object(repo, "run_cmd", side_effect=command), \
                patch.object(repo, "site_resource_checks", side_effect=check_site), \
                redirect_stdout(io.StringIO()) as out:
            rc = cli.main(["repo-baseline", "--root", str(root), "--json", *opts])
        return rc, json.loads(out.getvalue()), npm, sites

    def test_installed_manifests_do_not_supply_errors_versions_or_automatic_queries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.package(root / "packages" / "own", "project-ui")
            for env_dir, lib in ((".venv", "lib/python3.12/site-packages"),
                                 ("tools/build-python", "Lib/site-packages")):
                env = root / env_dir
                env.mkdir(parents=True)
                (env / "pyvenv.cfg").write_text("home = /example/python\n", encoding="utf-8")
                self.package(env / lib / "tool" / "assets", "bundled-ui")
                self.package(env / lib / "old-copy", "project-ui", "0.2.0")
                (env / lib / "tool" / "package.json").write_text("{", encoding="utf-8")

            rc, report, npm, sites = self.baseline(root)
            self.assertEqual((rc, report["errors"]), (0, []))
            self.assertEqual([m["name"] for m in report["manifests"]["npm"]], ["project-ui"])
            self.assertEqual(npm, ["project-ui"])
            self.assertIs(report["registry"]["npm"]["project-ui"]["version_matches"], True)
            self.assertEqual(sites, ["https://project-ui.invalid"])
            rc, report, _, _ = self.baseline(root, "--npm", "bundled-ui")
            self.assertEqual(rc, 0)
            self.assertIsNone(report["registry"]["npm"]["bundled-ui"]["local_version"])
            self.assertNotIn("version_matches", report["registry"]["npm"]["bundled-ui"])

    def test_directory_name_is_not_a_boundary_and_explicit_package_can_be_audited(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            installed = root / ".venv" / "lib" / "python3.13t" / "site-packages" / "nested"
            self.package(installed, "ordinary-source")
            self.assertEqual(self.baseline(root)[2], ["ordinary-source"])
            (root / ".venv" / "pyvenv.cfg").write_text("home = /example/python\n", encoding="utf-8")
            self.package(root / ".venv" / "src", "outside-install-tree")
            self.assertEqual(self.baseline(root / ".venv")[2], ["outside-install-tree"])
            self.assertEqual(self.baseline(installed)[2], ["ordinary-source"])


if __name__ == "__main__":
    unittest.main()
