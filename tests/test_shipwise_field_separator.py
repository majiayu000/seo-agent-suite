"""A colon in a plain YAML key is not necessarily its mapping separator."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ShipwiseFieldSeparatorTests(unittest.TestCase):
    def run_record(self, body):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Fixture\n", encoding="utf-8")
            (root / "LICENSE").write_text("fixture\n", encoding="utf-8")
            record = root / "project.yaml"
            record.write_text("discoverability:\n" + body, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-m", "seo_agent_suite", "repo-baseline", "--root", tmp,
                 "--project-yaml", str(record), "--json"], cwd=root,
                env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "PATH": ""},
                capture_output=True, text=True, timeout=10,
            )

    def test_unseparated_colon_does_not_certify_boolean(self):
        for suffix in ("", " # release: ready"):
            with self.subTest(suffix=suffix):
                result = self.run_record("  social_image_set:true" + suffix + "\n")
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("unsupported discoverability line", result.stderr)
                self.assertNotIn("social_image_set:true", result.stderr)

    def test_non_ascii_spaces_are_scalar_content_not_comment_separators(self):
        for gap in ("\u00a0", "\u202f", "\u3000"):
            with self.subTest(gap=repr(gap)):
                result = self.run_record(
                    f"  social_image_set: true{gap}#pending\n"
                    f"  description: Docs{gap}#guide \t# real comment\n"
                    f"  keywords:\n    - {gap}#topic\n"
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report["shipwise"]["discoverability"], {
                    "social_image_set": f"true{gap}#pending",
                    "description": f"Docs{gap}#guide",
                    "keywords": [f"{gap}#topic"],
                })
                self.assertTrue(any(error.get("check") == "social_image_set"
                                    for error in report["errors"]))

    def test_space_and_tab_still_separate_comments(self):
        for gap in (" ", "\t"):
            with self.subTest(gap=repr(gap)):
                result = self.run_record(
                    f"  social_image_set: true{gap}# enabled\n"
                    f'  description: "Docs #1"{gap}# comment\n'
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["shipwise"]["discoverability"],
                                 {"social_image_set": True, "description": "Docs #1"})

    def test_colon_inside_plain_key_is_preserved(self):
        result = self.run_record(
            "  description:alt: alternate\n  description :\tDocs: guide\n"
            "  social_image_set:\ttrue\n  keywords: # list: keyword evidence\n    - a:b\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        block = json.loads(result.stdout)["shipwise"]["discoverability"]
        self.assertEqual(block, {"description:alt": "alternate", "description": "Docs: guide",
                                 "social_image_set": True, "keywords": ["a:b"]})


if __name__ == "__main__":
    unittest.main()
