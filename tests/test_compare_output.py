"""Offline comparison CLI output failures must not masquerade as input failures."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli
from test_comparison_metadata import attach, report_fixture

DIAGNOSTIC = "seo-agent compare: could not write result to stdout"


class CompareOutputTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.path = Path(self.root.name) / "record.json"
        self.path.write_text(json.dumps(attach(report_fixture())), encoding="utf-8")
        self.env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        self.env.pop("PYTHONUNBUFFERED", None)

    def test_closed_pipeline_is_not_an_incomparable_report(self):
        for flags in ([], ["-u"]):
            for options in ([], ["--json"]):
                with self.subTest(flags=flags, options=options):
                    # The reader is already closed, so there is no pipeline race.
                    read_fd, write_fd = os.pipe()
                    os.close(read_fd)
                    with os.fdopen(write_fd, "wb", buffering=0) as destination:
                        proc = subprocess.run(
                            [sys.executable, *flags, "-m", "seo_agent_suite", "compare",
                             str(self.path), str(self.path), *options], stdout=destination,
                            stderr=subprocess.PIPE, env=self.env, text=True, timeout=10,
                        )
                    self.assertEqual(proc.returncode, 3, proc.stderr)
                    self.assertEqual(proc.stderr.strip(), DIAGNOSTIC)

    def test_broken_shared_stdout_and_stderr_keep_output_failure_exit(self):
        for flags in ([], ["-u"]):
            for options in ([], ["--json"]):
                with self.subTest(flags=flags, options=options):
                    read_fd, write_fd = os.pipe()
                    os.close(read_fd)
                    with os.fdopen(write_fd, "wb", buffering=0) as destination:
                        proc = subprocess.run(
                            [sys.executable, *flags, "-m", "seo_agent_suite", "compare",
                             str(self.path), str(self.path), *options], stdout=destination,
                            stderr=subprocess.STDOUT, env=self.env, timeout=10,
                        )
                    self.assertEqual(proc.returncode, 3)

    def test_embedded_flush_failure_keeps_callers_stdout(self):
        class FlushFailure(io.StringIO):
            def flush(self):
                raise OSError("output unavailable")

        stream = FlushFailure()
        with redirect_stdout(stream), redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(cli.main(["compare", str(self.path), str(self.path), "--json"]), 3)
            self.assertIs(sys.stdout, stream)
            self.assertEqual(stderr.getvalue().strip(), DIAGNOSTIC)

    @unittest.skipUnless(os.name == "posix", "Closing stdout in child needs POSIX.")
    def test_absent_stdout(self):
        proc = subprocess.run(
            [sys.executable, "-m", "seo_agent_suite", "compare", str(self.path), str(self.path)],
            preexec_fn=lambda: os.close(1), stderr=subprocess.PIPE,
            env=self.env, text=True, timeout=10,
        )
        self.assertEqual(proc.returncode, 3, proc.stderr)
        self.assertEqual(proc.stderr.strip(), DIAGNOSTIC)


if __name__ == "__main__":
    unittest.main()
