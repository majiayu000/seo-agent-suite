"""A Shipwise record must not select one of two conflicting top-level declarations."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class ShipwiseRootKeyTests(unittest.TestCase):
    def run_record(self, text, *options):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Fixture\n", encoding="utf-8")
            (root / "LICENSE").touch()
            record = root / "project.yaml"
            record.write_bytes(text.encode("utf-8"))
            return subprocess.run(
                [sys.executable, "-m", "seo_agent_suite", "repo-baseline", "--root", tmp,
                 "--project-yaml", str(record), "--json", *options],
                cwd=root, env={**os.environ, "PATH": "", "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
                capture_output=True, text=True, timeout=10,
            )

    def test_repeated_root_key_is_rejected_at_the_second_declaration(self):
        block = "discoverability:\n  description: first\n"
        for text, line in (
            (block + "discoverability:\n  topics:\n    - INVALID TOPIC\n", 3),
            (block + "other:\n  description: elsewhere\n# comment\ndiscoverability : # again\n", 6),
            ("discoverability: {}\n" + block, 2),
            (block + "discoverability: []\n", 3),
        ):
            for options in ((), ("--max-input-bytes", "512")):
                with self.subTest(text=text, options=options):
                    result = self.run_record(text, *options)
                    self.assertEqual(result.returncode, 2, result.stdout)
                    self.assertEqual(result.stdout, "")
                    self.assertIn(f"duplicate top-level discoverability key at line {line}", result.stderr)
                    self.assertNotIn("INVALID TOPIC", result.stderr)

    def test_quoted_root_and_equivalent_escaped_key(self):
        for key in ("'discoverability'", '"discoverability"', r'"disco\u0076erability"'):
            with self.subTest(key=key):
                result = self.run_record(f'{key} : # selected\n  description: current\n'
                                         '"discoverability:alt":\n  description: unrelated\n')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["shipwise"]["discoverability"],
                                 {"description": "current"})

    def test_equivalent_root_spellings_reject_conflicting_records(self):
        cases = (("discoverability", '"discoverability"'),
                 ("'discoverability'", "discoverability"),
                 (r'"disco\u0076erability"', "'discoverability'"))
        for first, second in cases:
            for options in ((), ("--max-input-bytes", "512")):
                with self.subTest(first=first, second=second, options=options):
                    text = f"{first}:\n  social_image_set: true\n{second}: {{}}\n"
                    result = self.run_record(text, *options)
                    self.assertEqual(result.returncode, 2, result.stdout)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("duplicate top-level discoverability key at line 3", result.stderr)

    def test_unicode_separators_in_comments_cannot_create_declarations(self):
        for char in ("\u0085", "\u2028", "\u2029"):
            text = ("discoverability:\n  description: Docs\n"
                    f"  # pending{char}  social_image_set: true\n")
            for options in ((), ("--max-input-bytes", str(len(text.encode())))):
                with self.subTest(char=repr(char), options=options):
                    result = self.run_record(text, *options)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    shipwise = json.loads(result.stdout)["shipwise"]
                    self.assertEqual(shipwise["discoverability"], {"description": "Docs"})
                    self.assertEqual(shipwise["checks"]["social_image_set"]["status"], "error")

    def test_unicode_separators_remain_in_values_across_physical_eol_styles(self):
        for eol in ("\n", "\r", "\r\n"):
            value = "一\u0085二\u2028三\u2029四"
            text = eol.join(("discoverability:", f'  description: "{value}"',
                             "  keywords:", f"    - {value}", ""))
            for options in ((), ("--max-input-bytes", str(len(text.encode())))):
                with self.subTest(eol=repr(eol), options=options):
                    result = self.run_record(text, *options)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout)["shipwise"]["discoverability"],
                                     {"description": value, "keywords": [value]})

    def test_other_scopes_do_not_replace_or_duplicate_the_selected_record(self):
        text = ("other:\n  discoverability: nested\n"
                "discoverability:\n  description: selected\n"
                "extra:\n  discoverability: nested again\n"
                "discoverability:alt: separate root key\n")
        trailers = ("", "--- # another document\ndiscoverability:\n  description: second\n",
                    "...\n---\ndiscoverability:\n  description: second\n")
        for tail in trailers:
            with self.subTest(tail=tail):
                result = self.run_record(text + tail)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["shipwise"]["discoverability"],
                                 {"description": "selected"})


if __name__ == "__main__":
    unittest.main()
