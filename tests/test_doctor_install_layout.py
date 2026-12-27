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
