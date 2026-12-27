"""Exercise doctor from isolated package layouts without a checkout fallback."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "src" / "seo_agent_suite"


class DoctorInstallLayoutTests(unittest.TestCase):
    def test_absent_partial_and_complete_collectors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            package = root / "seo_agent_suite"
            shutil.copytree(PACKAGE, package, ignore=shutil.ignore_patterns("__pycache__", "collectors"))
            collectors = package / "collectors"
            for layout, files, flags in (
                ("absent", (), (False, False, False)),
                ("partial", ("__init__.py", "repo_seo_baseline.py"), (True, False, False)),
                ("complete", ("site_meta_audit.py", "public_http.py"), (True, True, True)),
            ):
                with self.subTest(layout=layout):
                    if files:
                        collectors.mkdir(exist_ok=True)
                        for name in files:
                            (collectors / name).touch()
                    # No site-packages, user environment paths or external tools are needed.
                    run = subprocess.run([sys.executable, "-E", "-S", "-B", "-m", "seo_agent_suite", "doctor"],
                                         cwd=root, capture_output=True, text=True, check=False)
                    self.assertEqual(run.returncode, 0 if all(flags) else 1, run.stderr)
                    self.assertEqual(run.stderr, "")
                    result = json.loads(run.stdout)
                    self.assertEqual(result["status"], "ok" if all(flags) else "error")
                    checks = result["doctor"]
                    self.assertEqual(checks["scripts_dir"], None if layout == "absent" else str(collectors))
                    self.assertEqual(tuple(checks[k] for k in
                                           ("has_repo_script", "has_site_script", "has_public_http")), flags)

    def test_mcp_extra_checks_the_server_import_without_starting_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Exclude installed packages. Exercise the checkout alongside each
            # synthetic SDK layout, in a new interpreter for every probe.
            entry = (
                "import runpy, sys; "
                f"sys.path[:0] = [{str(root)!r}, {str(PACKAGE.parent)!r}]; "
                "runpy.run_module('seo_agent_suite', run_name='__main__')"
            )
            args = [sys.executable, "-I", "-S", "-B", "-c", entry]
            for layout, files, expected in (
                ("absent", {}, False),
                ("top-level only", {"mcp/__init__.py": ""}, False),
                ("missing class", {"mcp/server/__init__.py": "", "mcp/server/fastmcp.py": ""}, False),
                ("importable", {"mcp/server/fastmcp.py": "class FastMCP:\n"
                                 "    def __init__(self, *args, **kwargs):\n"
                                 "        raise AssertionError('doctor started the server')\n"}, True),
            ):
                with self.subTest(layout=layout):
                    for name, contents in files.items():
                        path = root / name
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(contents, encoding="utf-8")
                    run = subprocess.run([*args, "doctor"], capture_output=True, text=True, timeout=10)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    result = json.loads(run.stdout)
                    self.assertEqual(result["status"], "ok")
                    self.assertIs(result["doctor"]["mcp_extra"], expected)
