"""YAML key/value mapping separators must respect plain scalar syntax."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ShipwiseFieldSeparatorTests(unittest.TestCase):
    def run_record(self, body, *options):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Fixture\n", encoding="utf-8")
            (root / "LICENSE").write_text("fixture\n", encoding="utf-8")
            record = root / "project.yaml"
            record.write_text("discoverability:\n" + body, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-m", "seo_agent_suite", "repo-baseline", "--root", tmp,
                 "--project-yaml", str(record), "--json", *options], cwd=root,
                env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "PATH": ""},
                capture_output=True, text=True, timeout=10,
            )

    def test_quoted_keys_use_same_type_and_item_checks_as_plain_names(self):
        for key in ('"topics"', "'topics'", r'"to\u0070ics"'):
            with self.subTest(key=key):
                result = self.run_record(f"  {key}:\n    - NOT VALID\n")
                self.assertEqual(result.returncode, 1, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report["shipwise"]["discoverability"], {"topics": ["NOT VALID"]})
                self.assertEqual([e["check"] for e in report["errors"]], ["topics_format"])

    def test_quoted_and_plain_keys_share_duplicate_identity(self):
        result = self.run_record("  description: first\n  'description': second\n")
        self.assertEqual(result.returncode, 2)
        self.assertIn("duplicate discoverability key at line 3", result.stderr)

    def test_separators_and_quotes_in_member_names_are_data(self):
        result = self.run_record("  'extra: # key': note\n  'own''er': value\n"
                                 '  "social_image_set": true\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        block = json.loads(result.stdout)["shipwise"]["discoverability"]
        self.assertEqual(block, {"extra: # key": "note", "own'er": "value", "social_image_set": True})

    def test_malformed_quoted_key_is_rejected(self):
        result = self.run_record('  "topics: value\n')
        self.assertEqual(result.returncode, 2)
        self.assertIn("unsupported discoverability line", result.stderr)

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
            "  description:alt: alternate\n  description :\t\"Docs: guide\"\n"
            "  social_image_set:\ttrue\n  keywords: # list: keyword evidence\n    - a:b\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        block = json.loads(result.stdout)["shipwise"]["discoverability"]
        self.assertEqual(block, {"description:alt": "alternate", "description": "Docs: guide",
                                 "social_image_set": True, "keywords": ["a:b"]})

    def test_plain_scalar_cannot_contain_mapping_separator(self):
        cases = ("Docs: guide", "Docs:\tguide", "Docs:", "Docs: # trailing comment",
                 "!!str Docs: guide")
        for value in cases:
            for options in ((), ("--max-input-bytes", "512")):
                with self.subTest(value=value, options=options):
                    result = self.run_record("  description: " + value + "\n", *options)
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("mapping separator", result.stderr)
                    self.assertNotIn(value, result.stderr)

    def test_real_scalar_text_keeps_colons(self):
        cases = (('"Docs: guide"', "Docs: guide"), ("'Docs: guide'", "Docs: guide"),
                 ("pkg:tool", "pkg:tool"), ("Docs:\u00a0guide", "Docs:\u00a0guide"),
                 ("Docs # note: guide", "Docs"),
                 ("https://example.invalid:8443/a", "https://example.invalid:8443/a"))
        for value, expected in cases:
            with self.subTest(value=value):
                result = self.run_record("  description: " + value + "\n")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["shipwise"]["discoverability"],
                                 {"description": expected})

    def test_sequence_mapping_is_still_structured_invalid_keyword_evidence(self):
        result = self.run_record("  keywords:\n    - type: install\n")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        check = report["shipwise"]["checks"]["keywords"]
        self.assertEqual(check["evidence"], [None])
        self.assertEqual(check["status"], "error")


if __name__ == "__main__":
    unittest.main()
