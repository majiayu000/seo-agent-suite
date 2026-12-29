"""A failed collector import must not poison later audits in the same process."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import redirect_stdout
from importlib.machinery import SourceFileLoader
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Event
from types import ModuleType
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli
from seo_agent_suite.paths import load_script


class CollectorLoadRecoveryTests(unittest.TestCase):
    def test_parallel_first_load_waits_for_initialization_and_retries_failure(self):
        for fail in (False, True):
            with (self.subTest(fail=fail), patch.dict(sys.modules),
                  patch.object(sys, "path", list(sys.path))):
                sys.modules.pop("public_http", None)
                entered, release, started = Event(), Event(), Event()
                attempts = []
                execute = SourceFileLoader.exec_module

                def gated(loader, module):
                    if module.__name__ == "public_http":
                        attempts.append(module)
                        if len(attempts) == 1:
                            entered.set()
                            if not release.wait(5):
                                raise TimeoutError("first import was not released")
                            if fail:
                                raise ImportError("fixture initialization failed")
                    return execute(loader, module)

                def observe():
                    started.set()
                    return load_script("public_http.py").USER_AGENT

                with patch.object(SourceFileLoader, "exec_module", gated), ThreadPoolExecutor(2) as pool:
                    first = pool.submit(load_script, "public_http.py")
                    try:
                        self.assertTrue(entered.wait(5))
                        second = pool.submit(observe)
                        self.assertTrue(started.wait(5))
                        wait([second], timeout=0.15)
                    finally:
                        release.set()
                    if fail:
                        with self.assertRaisesRegex(ImportError, "fixture initialization failed"):
                            first.result(5)
                    else:
                        self.assertIs(first.result(5), attempts[0])
                    self.assertEqual(second.result(5), sys.modules["public_http"].USER_AGENT)
                    self.assertEqual(len(attempts), 2 if fail else 1)

    def test_repo_audit_retries_after_a_dependency_is_restored(self):
        with (tempfile.TemporaryDirectory() as root, patch.dict(sys.modules),
              patch.object(sys, "path", list(sys.path)), patch.dict(os.environ, {"PATH": ""})):
            sys.modules.pop("repo_seo_baseline", None)
            sys.modules["public_http"] = None
            args = ["repo-baseline", "--root", root, "--json"]
            with self.assertRaisesRegex(ModuleNotFoundError, "public_http"):
                cli.main(args)

            del sys.modules["public_http"]
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(cli.main(args), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report["target"], {"kind": "repo", "id": str(Path(root).resolve())})
            self.assertEqual(report["status"], "ok")
            self.assertIs(load_script("repo_seo_baseline.py"), sys.modules["repo_seo_baseline"])

    def test_failed_replacement_restores_the_previous_cache_entry(self):
        other = ModuleType("repo_seo_baseline")
        other.__file__ = str(ROOT / "different-layout" / "repo_seo_baseline.py")
        for previous in (other, None):
            with (self.subTest(previous=previous), patch.dict(sys.modules),
                  patch.object(sys, "path", list(sys.path))):
                sys.modules["repo_seo_baseline"] = previous
                sys.modules["public_http"] = None
                with self.assertRaisesRegex(ModuleNotFoundError, "public_http"):
                    load_script("repo_seo_baseline.py")
                self.assertIs(sys.modules["repo_seo_baseline"], previous)


if __name__ == "__main__":
    unittest.main()
