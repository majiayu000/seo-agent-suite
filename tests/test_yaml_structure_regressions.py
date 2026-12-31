"""Offline regressions for the supported Shipwise block grammar."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import repo_seo_baseline as repo


class DiscoverabilityStructureTests(unittest.TestCase):
    def parse(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "project.yaml"
            path.write_text(text, encoding="utf-8")
            return repo.parse_shipwise_discoverability(path)

    def test_reserved_plain_starts_require_quoting(self):
        for token in ("@scope/package", "`command`"):
            for prefix in ("", "!!str ", "&label "):
                for sequence in (False, True):
                    with self.subTest(token=token, prefix=prefix, sequence=sequence):
                        with self.assertRaisesRegex(ValueError, "reserved YAML indicator"):
                            repo.parse_scalar(prefix + token, sequence_item=sequence)
                        for quote in ("'", '"'):
                            self.assertEqual(repo.parse_scalar(prefix + quote + token + quote,
                                                               sequence_item=sequence), token)
                        self.assertEqual(repo.parse_scalar("before" + token, sequence_item=sequence),
                                         "before" + token)

    def test_nested_fields_are_not_promoted_to_direct_fields(self):
        for indentation in ("   ", "    ", "      ", "  \t"):
            with self.subTest(indentation=repr(indentation)):
                with self.assertRaisesRegex(ValueError, "unsupported"):
                    self.parse("discoverability:\n  nested:\n" + indentation +
                               "primary_keyword: nested-only\n")

    def test_comments_do_not_change_the_direct_record(self):
        expected = {"primary_keyword": "synthetic keyword", "topics": ["synthetic topic"]}
        variants = [
            "discoverability:\n  primary_keyword: synthetic keyword\n  topics:\n    - synthetic topic\n",
            "discoverability: # record\n  primary_keyword: synthetic keyword\n  topics: # list\n    - synthetic topic\n",
            "discoverability:\n  primary_keyword: synthetic keyword\n# comment\n  topics:\n    - synthetic topic\n",
            "discoverability:\n  primary_keyword: synthetic keyword\n  # comment\n  topics:\n    # comment\n    - synthetic topic\n",
        ]
        for text in variants:
            with self.subTest(text=text):
                self.assertEqual(self.parse(text), expected)

    def test_repeated_direct_fields_are_errors_even_when_values_agree(self):
        for fields, duplicate_line in (
            ("  description: first\n  description: second\n", 3),
            ("  description : same\n  # keep the original line number\n  description: same\n", 4),
            ("  topics: []\n  topics:\n    - new-topic\n", 3),
            ("  keywords:\n    - first\n  keywords: replacement\n", 4),
        ):
            with self.subTest(fields=fields):
                with self.assertRaisesRegex(ValueError, f"duplicate discoverability key at line {duplicate_line}$"):
                    self.parse("discoverability:\n" + fields)

    def test_package_cli_does_not_certify_a_replaced_topics_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Synthetic project\n", encoding="utf-8")
            (root / "LICENSE").write_text("Synthetic fixture\n", encoding="utf-8")
            yaml = root / "project.yaml"
            src = Path(__file__).resolve().parents[1] / "src"
            cmd = [sys.executable, "-m", "seo_agent_suite", "repo-baseline", "--root", str(root),
                   "--project-yaml", str(yaml), "--json"]
            env = {**os.environ, "PATH": "", "PYTHONPATH": str(src)}
            invalid = "  topics:\n    - INVALID TOPIC\n"
            valid = "  topics:\n    - valid-topic\n"

            def run(fields, *options):
                yaml.write_text("discoverability:\n" + fields, encoding="utf-8")
                return subprocess.run(cmd + list(options), cwd=root, env=env, capture_output=True,
                                      text=True, timeout=10)

            for options in ((), ("--max-input-bytes", "1024")):
                with self.subTest(options=options):
                    result = run(invalid + valid, *options)
                    self.assertEqual(result.returncode, 2, result.stdout)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("duplicate discoverability key at line 4", result.stderr)
                    self.assertNotIn("INVALID TOPIC", result.stderr)

            result = run(invalid)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("topics_format", {e["check"] for e in json.loads(result.stdout)["errors"]})
            result = run(valid + "  keywords:\n    - valid-topic\n")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["shipwise"]["discoverability"],
                             {"topics": ["valid-topic"], "keywords": ["valid-topic"]})

    def test_compact_block_collections_are_not_keyword_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Fixture\n", encoding="utf-8")
            (root / "LICENSE").write_text("fixture\n", encoding="utf-8")
            project = root / "project.yaml"
            src = Path(__file__).resolve().parents[1] / "src"
            cmd = [sys.executable, "-m", "seo_agent_suite", "repo-baseline", "--root", tmp,
                   "--project-yaml", str(project), "--json"]
            env = {**os.environ, "PATH": "", "PYTHONPATH": str(src)}

            def run(entries):
                project.write_text("discoverability:\n  keywords:\n" +
                                   "".join("    - " + entry + "\n" for entry in entries), encoding="utf-8")
                return subprocess.run(cmd, cwd=root, env=env, text=True, capture_output=True, timeout=10)

            bad = run(["first", "type: install", "- nested", "type:", "? key", "last"])
            self.assertEqual(bad.returncode, 1, bad.stderr)
            evidence = json.loads(bad.stdout)
            check = evidence["shipwise"]["checks"]["keywords"]
            self.assertEqual(check["evidence"], ["first", None, None, None, None, "last"])
            self.assertEqual(check["status"], "error")
            self.assertIn("[1, 2, 3, 4]", check["reason"])
            self.assertIn("keywords", {row.get("check") for row in evidence["errors"]})

            quoted_key = run(['"quoted key": value'])
            self.assertEqual(quoted_key.returncode, 1, quoted_key.stderr)
            self.assertEqual(json.loads(quoted_key.stdout)["shipwise"]["checks"]["keywords"]["evidence"], [None])

            good = run(["'type: install'", '"- nested"', "https://example.invalid/docs", "type:value",
                        "-word", "?word", "first # comment: ignored", "'trailing:'"])
            self.assertEqual(good.returncode, 0, good.stderr)
            check = json.loads(good.stdout)["shipwise"]["checks"]["keywords"]
            self.assertEqual(check["status"], "ok")
            self.assertEqual(check["evidence"], ["type: install", "- nested", "https://example.invalid/docs",
                                                 "type:value", "-word", "?word", "first", "trailing:"])

    def test_following_top_level_block_is_not_absorbed(self):
        self.assertEqual(self.parse(
            "discoverability:\n  primary_keyword: direct\nother:\n  primary_keyword: elsewhere\n"
        ), {"primary_keyword": "direct"})


if __name__ == "__main__":
    unittest.main()
