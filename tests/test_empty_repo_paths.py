"""Explicit empty repository paths must not silently broaden or skip an audit."""
from __future__ import annotations

import io
import json
import os
import sys
import subprocess
import tempfile
import unittest
from contextlib import chdir, redirect_stderr
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import mcp_server


class FakeMCP:
    def __init__(self, *args, **kwargs):
        self.tools = {}

    def tool(self):
        def register(function):
            self.tools[function.__name__] = function
            return function
        return register


class EmptyRepoPathsTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        (self.root / "README.md").write_text("# Fixture\n", encoding="utf-8")
        (self.root / "LICENSE").touch()
        self.record = "discoverability:\n  topics:\n    - INVALID\n"
        for filename in ("release.yaml", "record with spaces.yaml"):
            (self.root / filename).write_text(self.record, encoding="utf-8")

    def invoke(self, entry, *args):
        # The fixture has no package or homepage to query. Hide external tools.
        env = {**os.environ, "PATH": "", "PYTHONPATH": str(ROOT / "src"),
               "PYTHONDONTWRITEBYTECODE": "1"}
        return subprocess.run(
            [sys.executable, *entry, "--json", *args], cwd=self.root, env=env,
            capture_output=True, text=True, timeout=10, check=False,
        )

    def entries(self):
        return ((str(ROOT / "scripts/repo_seo_baseline.py"),),
                ("-m", "seo_agent_suite", "repo-baseline"),
                ("-m", "seo_agent_suite", "repo"))

    def test_explicit_empty_paths_are_input_errors(self):
        for entry in self.entries():
            for option in ("--root", "--project-yaml"):
                for args in ((option + "=",), (option, "")):
                    with self.subTest(entry=entry, args=args):
                        result = self.invoke(entry, *args)
                        self.assertEqual(result.returncode, 2, result.stdout)
                        self.assertEqual(result.stdout, "")
                        self.assertIn(option + " must be a nonempty path", result.stderr)

    def test_omitted_options_and_real_paths_keep_existing_semantics(self):
        for entry in self.entries():
            for args in ((), ("--root=.",), ("--root", str(self.root))):
                with self.subTest(entry=entry, args=args):
                    result = self.invoke(entry, *args)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    payload = json.loads(result.stdout)
                    self.assertEqual(payload["root"], str(self.root.resolve()))
                    self.assertEqual(payload["shipwise"], {})

            for name in ("release.yaml", "record with spaces.yaml"):
                with self.subTest(entry=entry, name=name):
                    result = self.invoke(entry, "--project-yaml", name)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    payload = json.loads(result.stdout)
                    self.assertEqual(payload["shipwise"]["project_yaml"], str((self.root / name).resolve()))
                    self.assertEqual(payload["shipwise"]["checks"]["topics_format"]["status"], "error")
                    self.assertEqual([err["check"] for err in payload["errors"]], ["topics_format"])

    def test_mcp_reports_empty_paths_as_invalid_arguments(self):
        with patch.object(mcp_server, "_require_mcp", return_value=FakeMCP):
            tool = mcp_server.build_server().tools["repo_baseline"]
        for args in ({"root": ""}, {"root": str(self.root), "project_yaml": ""}):
            with self.subTest(args=args), redirect_stderr(io.StringIO()), \
                    chdir(self.root), patch.dict(os.environ, {"PATH": ""}):
                payload = json.loads(tool(**args))
                self.assertEqual(payload["exit_code"], 2)
                self.assertEqual(payload["status"], "error")
                self.assertEqual(payload["errors"][0]["reason_code"], "invalid_arguments")
                self.assertEqual(payload["findings"], [])


if __name__ == "__main__":
    unittest.main()
