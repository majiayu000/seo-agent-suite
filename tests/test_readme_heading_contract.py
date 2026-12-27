#!/usr/bin/env python3
"""Bounded lexical ATX/fence evidence, not a Markdown rendering contract."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('readme_contract', ROOT / 'scripts/repo_seo_baseline.py')
repo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repo)


class ReadmeHeadingContract(unittest.TestCase):
    def collect(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'README.md').write_bytes(text.encode('utf-8'))
            return repo.collect_readmes(root)[0]

    def test_atx_levels_and_raw_unicode_evidence(self):
        for level in range(1, 7):
            for indent in range(4):
                heading = '#' * level + '\t 中文 café 👩🏽\u200d💻 **title** ###'
                with self.subTest(level=level, indent=indent):
                    self.assertEqual(self.collect(' ' * indent + heading + '  \n')['first_heading'], heading)

    def test_empty_atx_heading_is_still_evidence(self):
        for heading in ('#', '######', '## \t'):
            with self.subTest(heading=heading):
                self.assertEqual(self.collect(heading)['first_heading'], heading.strip())

    def test_non_heading_prefixes_do_not_win(self):
        for prefix in ('#hashtag', '####### invalid', '\\# escaped', '    # code', '\t# code', ' \t# code', '\u00a0# no', '#\u00a0no', '> # quote', '- # list'):
            with self.subTest(prefix=prefix):
                self.assertEqual(self.collect(prefix + '\n# Actual 标题\n')['first_heading'], '# Actual 标题')

    def test_backtick_and_tilde_fences(self):
        for fence in ('```', '~~~~'):
            for indent in range(4):
                prefix = ' ' * indent
                with self.subTest(fence=fence, indent=indent):
                    text = prefix + fence + 'sh\n# shell comment\n' + prefix + fence + '\t \n## Actual\n'
                    self.assertEqual(self.collect(text)['first_heading'], '## Actual')

    def test_close_requires_matching_character_length_and_no_info(self):
        for false_close in ('```', '~~~~', '`````sh', '````` # trailing', '    `````', '\t`````'):
            with self.subTest(false_close=false_close):
                text = '````sh\n' + false_close + '\n# Still code\n`````\n## Actual\n'
                self.assertEqual(self.collect(text)['first_heading'], '## Actual')

    def test_unclosed_fence_suppresses_until_eof(self):
        for opener in ('```sh', '~~~', '````'):
            with self.subTest(opener=opener):
                self.assertIsNone(self.collect(opener + '\n# Code only\n')['first_heading'])

    def test_invalid_openers_and_backtick_info(self):
        for opener in ('``', '~~', '    ```', '\t~~~', '```bad`info'):
            with self.subTest(opener=opener):
                self.assertEqual(self.collect(opener + '\n# Actual\n')['first_heading'], '# Actual')
        self.assertIsNone(self.collect('~~~info`allowed\n# Still code\n')['first_heading'])

    def test_multiple_fences_and_first_heading_selection(self):
        text = '```sh\n# one\n```\n~~~md\n## two\n~~~~\n### First\n# Later\n'
        self.assertEqual(self.collect(text)['first_heading'], '### First')

    def test_missing_heading_and_unsupported_setext(self):
        for text in ('', '\n \n', 'Title\n=====\n', 'plain text\n#hashtag\n'):
            with self.subTest(text=text):
                self.assertIsNone(self.collect(text)['first_heading'])

    def test_utf8_signature_before_heading_or_fence(self):
        for prefix in ('', ' ```sh\n# Example\n ```\n', '~~~\n# Example\n~~~\n'):
            with self.subTest(prefix=prefix):
                text = prefix + '# 审计 \ufeff title\n## Later\n'
                self.assertEqual(self.collect('\ufeff' + text), self.collect(text))

    def test_only_one_initial_signature_is_ignored_after_byte_admission(self):
        self.assertEqual(self.collect('\ufeff\ufeff# Text\n# Real\n')['first_heading'], '# Real')
        self.assertEqual(self.collect('Intro\n\ufeff# Text\n# Real\n')['first_heading'], '# Real')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = '# Title\r\n'.encode('utf-8-sig')
            (root / 'README.md').write_bytes(raw)
            self.assertEqual(repo.collect_readmes(root, len(raw))[0]['first_heading'], '# Title')
            self.assertEqual(repo.collect_readmes(root, len(raw) - 1)[0]['reason_code'], 'input_too_large')

    def test_other_readme_evidence_is_unchanged(self):
        text = '\n  ```sh  \n# ignored\n```\n  ## Title ###  \n\n'
        self.assertEqual(self.collect(text), {'path': 'README.md', 'line_count': 6, 'first_heading': '## Title ###', 'first_non_empty': '```sh'})

    def test_first_nonempty_preserves_whitespace_and_heading_evidence(self):
        for prefix in ("", "\n \t\n", "\u00a0\u2003\n", "\ufeff\n"):
            for line in ("  prose  ", "\t中文  ", "# Title", "  ~~~"):
                with self.subTest(prefix=prefix, line=line):
                    text = prefix + line + "\n" + "  subsequent text  \n" * 4096
                    row = self.collect(text)
                    self.assertEqual(row["first_non_empty"], line.strip())
                    self.assertEqual(row["line_count"], len(text.removeprefix("\ufeff").splitlines()))
                    self.assertEqual(row["first_heading"], "# Title" if line == "# Title" else None)
        for text in ("", "\n", " \t\n\u00a0\u2003", "\ufeff\n"):
            self.assertIsNone(self.collect(text)["first_non_empty"])

    def test_non_markdown_separators_stay_inside_one_source_line(self):
        for sep in ('\v', '\f', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029'):
            with self.subTest(sep=repr(sep)):
                first = 'Intro' + sep + '# Not a heading'
                row = self.collect(first + '\n## Actual\n')
                self.assertEqual((row['line_count'], row['first_non_empty'], row['first_heading']),
                                 (2, first, '## Actual'))
                fenced = '~~~text\nexample' + sep + '~~~\n# Still code\n~~~\n# After fence'
                self.assertEqual(self.collect(fenced)['first_heading'], '# After fence')

    def test_physical_line_counts_include_blank_lines_but_not_a_trailing_phantom(self):
        for eol in ('\r', '\n', '\r\n'):
            for text, count in (('', 0), (eol, 1), (eol * 2, 2), ('# A', 1),
                                ('# A' + eol, 1), ('# A' + eol * 2, 2)):
                with self.subTest(text=repr(text)):
                    self.assertEqual(self.collect(text)['line_count'], count)

    def test_packaged_cli_uses_physical_lines_with_or_without_a_byte_limit(self):
        first = 'Intro\u2028# Inline text'
        raw = (first + '\r\n## Actual\r').encode('utf-8-sig')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'README.md').write_bytes(raw)
            env = dict(os.environ, PATH='', PYTHONPATH=str(ROOT / 'src'))
            for flags in ([], ['--max-input-bytes', str(len(raw))]):
                with self.subTest(flags=flags):
                    result = subprocess.run([sys.executable, '-m', 'seo_agent_suite', 'repo-baseline',
                                             '--root', tmp, *flags, '--json'], cwd=tmp, env=env,
                                            capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout)['readmes'], [{
                        'path': 'README.md', 'line_count': 2, 'first_heading': '## Actual',
                        'first_non_empty': first,
                    }])

    def test_discovery_order_and_fence_state_per_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.github').mkdir()
            (root / 'docs').mkdir()
            (root / 'README.md').write_text('```\n# Unclosed\n')
            (root / '.github/readme.MD').write_text('## GitHub\n')
            (root / 'docs/ReadMe.txt').write_text('### Docs\n')
            (root / 'README-directory').mkdir()
            actual = repo.collect_readmes(root)
            self.assertEqual([item['path'] for item in actual], ['.github/readme.MD', 'README.md', 'docs/ReadMe.txt'])
            self.assertEqual([item['first_heading'] for item in actual], ['## GitHub', None, '### Docs'])

    def test_real_cli_json_contract_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'README.md').write_text('```sh\n# comment\n```\n# 标题 ###\n', encoding='utf-8')
            env = dict(os.environ, PATH='')
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/repo_seo_baseline.py'), '--root', str(root), '--json'], env=env, capture_output=True, text=True, encoding='utf-8', timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data['readmes'][0]['first_heading'], '# 标题 ###')
            self.assertEqual(data['status'], 'ok')
            self.assertEqual(data['errors'], [])
            self.assertTrue(data['community_files']['readme'])


if __name__ == '__main__':
    unittest.main()
