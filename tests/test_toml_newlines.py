"""Validate TOML from admitted bytes, without rewriting illegal line breaks."""
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli


class TomlNewlineTests(unittest.TestCase):
    def collect(self, root, cap):
        args = ["repo", "--root", str(root), "--json"]
        if cap is not None:
            args.extend(["--max-input-bytes", str(cap)])
        with patch.dict(os.environ, {"PATH": ""}), redirect_stdout(io.StringIO()) as output:
            code = cli.main(args)
        return code, json.loads(output.getvalue())

    def test_bare_cr_does_not_supply_package_metadata(self):
        for filename, section, key in (("Cargo.toml", "package", "cargo"),
                                       ("pyproject.toml", "project", "python")):
            for template in ('[{s}]\rname="demo"\npublish=false\n',
                             '[{s}]\nname="demo"\npublish=false # comment\rdescription="hidden"\n',
                             '[{s}]\nname="demo"\npublish=false\ndescription="""A\rB"""\n'):
                raw = template.format(s=section).encode()
                with self.subTest(filename=filename, raw=raw), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    (root / filename).write_bytes(raw)
                    (root / "package.json").write_bytes(b'{"private":true}')
                    for cap in (None, len(raw)):
                        with self.subTest(cap=cap):
                            code, report = self.collect(root, cap)
                            self.assertEqual((code, report["status"]), (1, "error"))
                            self.assertEqual(report["manifests"][key]["status"], "error")
                            self.assertNotIn("name", report["manifests"][key])
                            errors = [(row["surface"], row["path"]) for row in report["errors"]]
                            self.assertEqual(errors, [("manifest", filename)])
                            self.assertTrue(report["errors"][0]["reason"].startswith("invalid TOML:"))
                            self.assertTrue(report["manifests"]["npm"][0]["private"])

    def test_lf_crlf_and_escaped_carriage_return_keep_their_meaning(self):
        for sep in (b"\n", b"\r\n"):
            raw = sep.join((b"[project]", b'name="demo"', br'description="A\rB"', b""))
            with self.subTest(sep=sep), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "pyproject.toml").write_bytes(raw)
                (root / "README.md").write_bytes(b"# Keep\rsecond")
                for cap in (None, len(raw)):
                    code, report = self.collect(root, cap)
                    self.assertEqual((code, report["errors"]), (0, []))
                    self.assertEqual(report["manifests"]["python"]["description"], "A\rB")
                    self.assertEqual(report["readmes"][0]["line_count"], 2)

    def test_size_error_precedes_toml_syntax_error(self):
        raw = b'[project]\rname="demo"\n'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_bytes(raw)
            code, report = self.collect(root, len(raw) - 1)
            self.assertEqual(code, 1)
            self.assertEqual(report["errors"][0]["reason_code"], "input_too_large")


if __name__ == "__main__":
    unittest.main()
