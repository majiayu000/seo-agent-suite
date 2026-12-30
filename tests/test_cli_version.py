"""Regression tests for the global version flag and argument boundaries."""

import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from seo_agent_suite import SCHEMA_VERSION, __version__, cli


class VersionFlagTests(unittest.TestCase):
    def invoke(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            patch.object(cli, "suite_root", return_value=Path("/fixture")),
            patch.object(cli, "load_script", side_effect=AssertionError("collector invoked")),
        ):
            try:
                code = cli.main(argv)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_version_exits_before_subcommand_dispatch_or_validation(self):
        expected = (
            f"seo-agent-suite {__version__}\n"
            f"schema_version {SCHEMA_VERSION}\n"
            f"suite_root {Path('/fixture')}\n"
        )
        for argv in (
            ["--version"],
            ["version"],
            ["--version", "compare", "-", "-", "--json"],
            ["--version", "compare"],
            ["--version", "site", "https://example.invalid", "--json"],
            ["--vers", "compare"],
        ):
            with self.subTest(argv=argv), patch("os.open", side_effect=AssertionError("file opened")):
                self.assertEqual(self.invoke(argv), (0, expected, ""))

    def test_module_entrypoint_only_dispatches_when_run_as_main(self):
        import runpy

        with patch.object(cli, "main", return_value=7) as dispatch:
            runpy.run_module("seo_agent_suite.__main__")
            dispatch.assert_not_called()
            with self.assertRaises(SystemExit) as exit_result:
                runpy.run_module("seo_agent_suite.__main__", run_name="__main__")
            self.assertEqual(exit_result.exception.code, 7)
            dispatch.assert_called_once_with()

    def test_version_uses_actual_sys_argv(self):
        with patch.object(sys, "argv", ["seo-agent", "--version", "compare"]):
            code, out, err = self.invoke(None)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], f"seo-agent-suite {__version__}")
        self.assertEqual(err, "")

    def test_literal_version_filename_remains_an_operand(self):
        for paths in (["--version", "other"], ["other", "--version"]):
            with (
                self.subTest(paths=paths),
                patch("os.open", return_value=107) as opened,
                patch("os.fstat", return_value=SimpleNamespace(st_mode=0o100444)),
                patch("os.fdopen", side_effect=lambda fd, mode: io.BytesIO(b"{}")),
                patch("os.close") as closed,
            ):
                code, out, err = self.invoke(["compare", "--json", "--", *paths])
                self.assertEqual(code, 1)
                self.assertEqual(err, "")
                self.assertEqual([call.args[0] for call in opened.call_args_list], paths)
                self.assertEqual(json.loads(out)["status"], "incomparable")
                closed.assert_not_called()

    def test_misplaced_version_option_and_normal_validation(self):
        for argv, diagnostic in (
            (["compare", "--version", "-", "-"], "unrecognized arguments"),
            (["--", "--version"], "invalid choice"),
            (["compare"], "required"),
        ):
            with self.subTest(argv=argv):
                code, out, err = self.invoke(argv)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn(diagnostic, err)
        code, out, err = self.invoke(["compare", "-", "-", "--json"])
        self.assertEqual(code, 2)
        self.assertEqual(err, "")
        self.assertEqual(json.loads(out)["reasons"], [
            {"input": "before", "code": "stdin_not_supported"},
            {"input": "after", "code": "stdin_not_supported"},
        ])

    def test_version_like_subcommand_arguments_are_not_reinterpreted(self):
        for argv in (["repo", "--npm=--version"], ["site", "--", "--version"]):
            with self.subTest(argv=argv), self.assertRaisesRegex(AssertionError, "collector invoked"):
                self.invoke(argv)


if __name__ == "__main__":
    unittest.main()
