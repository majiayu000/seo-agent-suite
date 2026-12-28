"""Explicit empty homepage selectors cannot silently disappear from a repo audit."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli


class ExplicitHomepageInputTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "README.md").write_text("# Fixture\n", encoding="utf-8")
        (self.root / "LICENSE").touch()

    def test_actual_entries_distinguish_omission_from_empty_input(self):
        env = {**os.environ, "PATH": "", "PYTHONPATH": str(ROOT / "src"),
               "PYTHONDONTWRITEBYTECODE": "1"}
        for entry in ((str(ROOT / "scripts/repo_seo_baseline.py"),),
                      ("-m", "seo_agent_suite", "repo-baseline"),
                      ("-m", "seo_agent_suite", "repo")):
            for options in ((), ("--homepage=",), ("--homepage", ""), ("--homepage", " \t")):
                with self.subTest(entry=entry, options=options):
                    result = subprocess.run(
                        [sys.executable, *entry, "--root", str(self.root), "--json", *options],
                        env=env, cwd=self.root, capture_output=True, text=True, timeout=10,
                    )
                    if options:
                        self.assertEqual(result.returncode, 2)
                        self.assertEqual(result.stdout, "")
                        self.assertIn("--homepage must be a nonempty http(s) URL", result.stderr)
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        report = json.loads(result.stdout)
                        self.assertEqual(report["site"], {})
                        self.assertEqual(report["readmes"][0]["first_heading"], "# Fixture")

    def test_repeated_selection_is_validated_before_auditing(self):
        collector = cli.load_script("repo_seo_baseline.py")
        url = "https://example.invalid/project/"
        with patch.object(collector, "site_resource_checks", return_value={}) as fetch, \
                patch.dict(os.environ, {"PATH": ""}):
            for values in ((url, ""), ("", url), (url,)):
                args = ["repo", "--root", str(self.root), "--json"]
                for value in values:
                    args.extend(["--homepage", value])
                fetch.reset_mock()
                with self.subTest(values=values), redirect_stdout(io.StringIO()) as output, \
                        redirect_stderr(io.StringIO()):
                    code = cli.main(args)
                    if "" in values:
                        self.assertEqual(code, 2)
                        fetch.assert_not_called()
                        self.assertEqual(output.getvalue(), "")
                    else:
                        self.assertEqual(code, 0)
                        fetch.assert_called_once_with(url)
                        self.assertEqual(json.loads(output.getvalue())["site"], {url: {}})


if __name__ == "__main__":
    unittest.main()
