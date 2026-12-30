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
    def test_nested_source_checkout_does_not_borrow_outer_collectors(self):
        outer = Path("/project")
        inner = outer / "worktrees" / "topic"
        names = ("repo_seo_baseline.py", "site_meta_audit.py", "public_http.py")
        for own in ((), names[1:], names):
            dirs = {outer / "scripts"}
            if own:
                dirs.add(inner / "scripts")
            files = {outer / "scripts" / n for n in names} | {inner / "scripts" / n for n in own}
            with (self.subTest(own=own),
                  patch.object(paths, "package_dir", return_value=inner / "src" / "seo_agent_suite"),
                  patch.object(paths.importlib.util, "find_spec", return_value=None),
                  patch.object(Path, "glob", return_value=[]),
                  patch.object(Path, "is_file", lambda p: p in files),
                  patch.object(Path, "is_dir", lambda p: p in dirs),
                  patch.object(mcp_server, "_require_mcp", side_effect=ImportError),
                  redirect_stdout(io.StringIO()) as stdout):
                code = cli.main(["doctor"])
                report = json.loads(stdout.getvalue())
                doctor = report["doctor"]
                self.assertEqual(code, 0 if own == names else 1)
                self.assertEqual(doctor["suite_root"], str(inner))
                self.assertEqual(doctor["scripts_dir"], str(inner / "scripts") if own else None)
                self.assertEqual(tuple(doctor[k] for k in
                                       ("has_repo_script", "has_site_script", "has_public_http")),
                                 tuple(n in own for n in names))

    def test_foreign_editable_finder_cannot_supply_collectors(self):
        foreign = Path("/editable/other/scripts")
        spec = SimpleNamespace(submodule_search_locations=[str(foreign)])
        checkout = Path("/active")
        source = checkout / "src" / "seo_agent_suite"
        installed = checkout / "site-packages" / "seo_agent_suite"
        names = ("repo_seo_baseline.py", "site_meta_audit.py", "public_http.py")
        for package, own, available, expected in (
            (source, checkout / "scripts", names, checkout / "scripts"),
            (source, checkout / "scripts", names[1:], checkout / "scripts"),
            (source, checkout / "scripts", (), None),
            (installed, installed / "collectors", names, installed / "collectors"),
            (installed, installed / "collectors", (), None),
        ):
            dirs = {foreign, own} if available else {foreign}
            files = {foreign / name for name in names} | {own / name for name in available}
            with (self.subTest(package=package, available=available),
                  patch.object(paths, "package_dir", return_value=package),
                  patch.object(paths.importlib.util, "find_spec", return_value=spec),
                  patch.object(Path, "glob", return_value=[]),
                  patch.object(Path, "is_file", lambda p: p in files),
                  patch.object(Path, "is_dir", lambda p: p in dirs),
                  patch.object(mcp_server, "_require_mcp", side_effect=ImportError),
                  redirect_stdout(io.StringIO()) as stdout):
                code = cli.main(["doctor"])
                checks = json.loads(stdout.getvalue())["doctor"]
                self.assertEqual(checks["scripts_dir"], str(expected) if expected else None)
                self.assertEqual(code, 0 if available == names else 1)
                self.assertEqual(tuple(checks[k] for k in
                                       ("has_repo_script", "has_site_script", "has_public_http")),
                                 tuple(name in available for name in names))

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
