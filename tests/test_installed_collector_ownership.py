"""Doctor must report the collectors for the importable installation."""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli, mcp_server, paths


class InstalledCollectorOwnershipTests(unittest.TestCase):
    def test_nested_install_and_checkout(self):
        checkout = Path("/project")
        outer = checkout / "scripts"
        names = ("repo_seo_baseline.py", "site_meta_audit.py", "public_http.py")
        for lib in (checkout / ".venv/lib/python3/site-packages",
                    checkout / ".venv/lib/python3/dist-packages", checkout / "vendor"):
            # pip --target writes regular wheel metadata under an arbitrary name.
            metadata = lib / "seo_agent_suite-0.2.0.dist-info"
            installed = lib / "seo_agent_suite"
            bundled = installed / "collectors"
            for case, package, visible, bundle, expected in (
                ("outer-only", installed, (outer,), None, None),
                ("unrelated-sibling", installed, (outer, lib / "scripts"), None, None),
                ("installed", installed, (outer, bundled), bundled, bundled),
                ("source", checkout / "src" / "seo_agent_suite", (outer,), None, outer),
            ):
                files = {d / n for d in visible for n in names} | {metadata / "METADATA"}
                spec = SimpleNamespace(submodule_search_locations=[str(bundle)]) if bundle else None
                with (self.subTest(layout=lib.name, case=case),
                      patch.object(mcp_server, "_require_mcp", side_effect=ImportError),
                      patch.object(paths, "package_dir", return_value=package),
                      patch.object(paths.importlib.util, "find_spec", return_value=spec),
                      patch.object(Path, "glob", lambda p, pattern: [metadata]
                                   if p == lib and pattern == "seo_agent_suite-*.dist-info" else []),
                      patch.object(Path, "is_file", lambda p: p in files),
                      patch.object(Path, "is_dir", lambda p: p in visible),
                      redirect_stdout(io.StringIO()) as stdout):
                    code = cli.main(["doctor"])
                    report = json.loads(stdout.getvalue())
                    self.assertEqual(code, 0 if expected else 1)
                    self.assertEqual(report["status"], "ok" if expected else "error")
                    self.assertEqual(report["doctor"]["suite_root"], str(checkout if case == "source" else lib))
                    self.assertEqual(report["doctor"]["scripts_dir"], str(expected) if expected else None)
