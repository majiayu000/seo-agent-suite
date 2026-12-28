"""Commands exported by site findings must replay the original positional target."""
import io
import json
import shlex
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from seo_agent_suite import cli


class SiteRetestArgumentsTests(unittest.TestCase):
    def audit(self, argv):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            try:
                code = cli.main(argv)
            except SystemExit as exc:
                code = exc.code
        self.assertEqual(code, 1, argv)
        return json.loads(out.getvalue())

    def test_generated_commands_replay_literal_targets_and_allowances(self):
        for target, options in (("--help", []), ("-h", ["--max-http-attempts", "1"]),
                                ("--json", ["--max-http-body-bytes", "64"])):
            with self.subTest(target=target), patch("socket.getaddrinfo", side_effect=AssertionError("unexpected DNS")):
                original = self.audit(["site-meta", *options, "--json", "--", target])
                action = next(f["action"] for f in original["findings"] if f["id"] == "site.fetch.failed")
                program, *argv = shlex.split(action["retest"])
                self.assertEqual(program, "seo-agent")
                replay = self.audit(argv)
                self.assertEqual(replay["target"], {"kind": "site", "id": target})
                self.assertEqual(replay["page"]["reason"], original["page"]["reason"])
                self.assertEqual(replay.get("execution", {}).get("limits"),
                                 original.get("execution", {}).get("limits"))


if __name__ == "__main__":
    unittest.main()
