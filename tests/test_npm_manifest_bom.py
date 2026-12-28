"""npm accepts a single leading UTF-8 stream signature in package.json."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/repo_seo_baseline.py"
spec = importlib.util.spec_from_file_location("npm_manifest_bom", SCRIPT)
repo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repo)

BOM = b"\xef\xbb\xbf"
MANIFEST = '{"name":"demo-fixture","version":"1.2.3","private":true,"description":"\ufeffhello"}'.encode("utf-8")


class NpmManifestBom(unittest.TestCase):
    def test_offline_cli_accepts_unsigned_and_signed_private_manifests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "package.json"
            for raw in (MANIFEST, BOM + MANIFEST):
                path.write_bytes(raw)
                for args in ([], ["--max-input-bytes", str(len(raw))]):
                    with self.subTest(signed=raw.startswith(BOM), args=args):
                        result = subprocess.run(
                            [sys.executable, str(SCRIPT), "--root", str(root), "--json", *args],
                            env={**os.environ, "PATH": ""}, capture_output=True, text=True, timeout=10,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
                        payload = json.loads(result.stdout)
                        self.assertEqual(payload["errors"], [])
                        self.assertEqual(payload["registry"], {"npm": {}, "crates": {}})
                        self.assertEqual(payload["manifests"]["npm"], [{
                            "path": "package.json", "name": "demo-fixture", "version": "1.2.3",
                            "private": True, "description": "\ufeffhello", "homepage": None,
                            "repository": None, "keywords": None, "publishConfig": None,
                        }])

    def test_admission_counts_the_signature_and_rejects_oversize_before_parse(self):
        raw = BOM + MANIFEST
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "package.json"
            path.write_bytes(raw)
            with patch.object(repo.json, "loads") as parse:
                data, error = repo.read_json(path, len(raw) - 1)
            parse.assert_not_called()
            self.assertIsNone(data)
            self.assertEqual(error["reason_code"], "input_too_large")
            self.assertEqual(repo.read_json(path, len(raw)), (json.loads(MANIFEST), None))

    def test_no_other_invalid_json_is_admitted(self):
        for raw in (BOM + BOM + MANIFEST, b" " + BOM + MANIFEST,
                    BOM + b"{", BOM + b"\xff", BOM + b'{"private":true,"value":NaN}'):
            with self.subTest(raw=raw), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "package.json"
                path.write_bytes(raw)
                for limit in (None, len(raw)):
                    data, error = repo.read_json(path, limit)
                    self.assertIsNone(data)
                    self.assertEqual(error["status"], "error")


if __name__ == "__main__":
    unittest.main()
