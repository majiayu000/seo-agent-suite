"""Installed CLI forwarding for opt-in collector limits; no live HTTP/provider calls."""
from __future__ import annotations

import io
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir, contextmanager, redirect_stdout, redirect_stderr
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from seo_agent_suite import cli
from seo_agent_suite.compare import compare_reports
from seo_agent_suite.report import enrich_site_result

URL = 'https://example.com/docs/'
HTML = b'<head><title>Observed</title></head>'


def invoke(args):
    with redirect_stdout(io.StringIO()) as out:
        code = cli.main(args)
    return code, json.loads(out.getvalue())


@contextmanager
def offline_site(*, html=HTML, content_type="text/html"):
    site = cli.load_script('site_meta_audit.py')
    http = cli.load_script('public_http.py')
    def connection(*args, **kwargs):
        conn = Mock()
        def request(method, path, headers):
            body = html if path == '/docs/' else b''
            response = Mock(status=200 if body else 404, length=len(body), chunked=False)
            response.read.side_effect = lambda size=-1: body if size < 0 else body[:size]
            hs = {'content-type': content_type if body else 'text/plain'}
            response.getheader.side_effect = hs.get
            response.getheaders.return_value = list(hs.items())
            conn.getresponse.return_value = response
        conn.request.side_effect = request
        return conn
    with patch.object(socket, 'getaddrinfo', return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]), \
            patch.object(http, 'select_proxy', return_value=None), \
            patch.object(http, 'PinnedHTTPSConnection', side_effect=connection), \
            patch.object(socket, 'socket', side_effect=AssertionError('network forbidden')):
        yield site


def without_time(value):
    if isinstance(value, dict):
        return {k: without_time(v) for k, v in value.items() if k != 'collected_at'}
    if isinstance(value, list):
        return [without_time(v) for v in value]
    return value


class CollectorLimitTests(unittest.TestCase):
    def test_usage_validation_and_help(self):
        for command, flag in [('site-meta', '--max-http-attempts'), ('site', '--max-http-body-bytes'),
                              ('repo-baseline', '--max-input-bytes'), ('repo', '--max-input-bytes')]:
            base = [command] + ([URL] if command.startswith('site') else [])
            for value in ('-1', '1.5', 'true', 'None'):
                with self.subTest(command=command, flag=flag, value=value), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as caught:
                        cli.main(base + [flag, value])
                    self.assertEqual(caught.exception.code, 2)
            with redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as caught:
                cli.main([command, '--help'])
            self.assertEqual(caught.exception.code, 0)
            self.assertIn(flag, out.getvalue())

    def test_no_page_capture_does_not_claim_site_checks_are_missing(self):
        for flag, reason_code, usage_key in (
            ('--max-http-attempts', 'http_attempt_budget_exhausted', 'http_attempts'),
            ('--max-http-body-bytes', 'http_body_budget_exhausted', 'http_body_bytes'),
        ):
            with self.subTest(flag=flag), patch.object(
                socket, 'getaddrinfo', side_effect=AssertionError('zero budget must not resolve DNS')
            ):
                args = ['site-meta', URL, flag, '0']
                code, report = invoke([*args, '--json'])
                self.assertEqual(code, 1)
                self.assertEqual(report['status'], 'error')
                self.assertEqual(report['page']['status'], 'unavailable')
                self.assertEqual(report['page']['reason_code'], reason_code)
                self.assertEqual(report['execution']['completion'], 'blocked')
                self.assertEqual(report['execution']['usage'][usage_key], 0)
                self.assertNotIn('checks', report)
                ids = {f['id'] for f in report['findings']}
                self.assertIn('site.assessment.page_fetch_error', ids)
                self.assertFalse(any(fid.startswith(('site.meta.', 'site.crawl.')) for fid in ids), ids)
                outcomes = [row['outcome'] for row in report['comparison']['evaluations']]
                self.assertEqual(outcomes, ['unknown'] * 5)
                with redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(cli.main(args), 1)
                self.assertIn('reason: ' + report['page']['reason'], out.getvalue())

    def test_site_retests_replay_the_same_http_allowances_and_url(self):
        for url, flags, finding_id in (
            (URL, ['--max-http-attempts', '1'], 'site.meta.description.missing'),
            (URL, ['--max-http-body-bytes', '256'], 'site.meta.description.missing'),
            (URL, ['--max-http-attempts', '3', '--max-http-body-bytes', '256'], 'site.meta.description.missing'),
            (URL + '?lang=en&view=guide', ['--max-http-attempts', '1'], 'site.fetch.failed'),
            (URL + '?lang=en&view=guide', [], 'site.fetch.failed'),
        ):
            with self.subTest(url=url, flags=flags), offline_site():
                code, report = invoke(['site', url, *flags, '--json'])
                row = next(f for f in report['findings'] if f['id'] == finding_id)
                # Tokenize shell punctuation as such: an unquoted '&' splits a command.
                lexer = shlex.shlex(row['action']['retest'], posix=True, punctuation_chars=True)
                lexer.whitespace_split = True
                lexer.commenters = ''
                command, *args = lexer
                self.assertEqual(command, 'seo-agent')
                self.assertEqual(args, ['site-meta', url, *flags, '--json'])
                replay_code, replay = invoke(args)
                self.assertEqual((replay_code, replay.get('execution')), (code, report.get('execution')))
                self.assertIn(finding_id, {f['id'] for f in replay['findings']})

    def test_redacted_url_does_not_offer_a_retest_for_a_different_target(self):
        requested = URL.replace('://', '://fixture-user@')
        for flags in ([], ['--max-http-attempts', '3', '--max-http-body-bytes', '256']):
            with self.subTest(flags=flags), offline_site():
                code, report = invoke(['site', requested, *flags, '--json'])
                self.assertEqual((code, report['page']['status'], report['url']), (1, 'error', URL))
                self.assertEqual(report['comparison']['provenance']['url_redaction'], 'applied')
                self.assertNotIn('fixture-user', json.dumps(report))
                failed = next(f for f in report['findings'] if f['id'] == 'site.fetch.failed')
                self.assertNotIn('retest', failed['action'])
                self.assertIn('original command', failed['action']['summary'])
                # The displayed URL is usable, but its result cannot verify the failed input.
                code, clean = invoke(['site', URL, *flags, '--json'])
                self.assertEqual((code, clean['page']['status']), (0, 'ok'))
                gap = next(f for f in clean['findings'] if f['id'] == 'site.meta.description.missing')
                self.assertEqual(shlex.split(gap['action']['retest']),
                                 ['seo-agent', 'site-meta', URL, *flags, '--json'])

    def test_incomplete_site_allowance_record_never_suggests_unbounded_retest(self):
        for execution in (None, {}, {'limits': {}}, {'limits': {'max_http_attempts': False}},
                          {'limits': {'max_http_attempts': -1}}, {'limits': {'max_http_body_bytes': '64'}},
                          {'limits': {'max_http_attempts': 1, 'future_limit': 2}}):
            with self.subTest(execution=execution):
                report = enrich_site_result({'url': URL, 'page': {'status': 'error'}, 'execution': execution})
                row = next(f for f in report['findings'] if f['id'] == 'site.fetch.failed')
                self.assertNotIn('retest', row['action'])
                self.assertIn('original command', row['action']['summary'])

    def test_site_direct_parity_actual_policy_and_exits(self):
        cases = ({}, {'max_http_attempts': 0}, {'max_http_attempts': 1},
                 {'max_http_body_bytes': 0}, {'max_http_body_bytes': 10},
                 {'max_http_body_bytes': 1000000},
                 {'max_http_attempts': 100, 'max_http_body_bytes': 1000000})
        for command in ('site-meta', 'site'):
            for options in cases:
                with self.subTest(command=command, options=options), offline_site() as site:
                    argv = [command, URL, '--json']
                    for key, value in options.items():
                        argv.extend(['--' + key.replace('_', '-'), str(value)])
                    with patch.object(cli, 'resolve_site_runtime_policy', wraps=cli.resolve_site_runtime_policy) as resolve:
                        code, report = invoke(argv)
                    resolve.assert_called_once_with(site, audit_options=options)
                    direct = enrich_site_result(site.audit(URL, **options))
                comparison = report.pop('comparison')
                self.assertEqual(without_time(report), without_time(direct))
                self.assertEqual(code, 0 if direct['page']['status'] == 'ok' else 1)
                self.assertEqual(comparison['scope']['configuration_status'], 'unknown' if options else 'verified')
                self.assertEqual(comparison['collection']['completion'], 'unknown' if options else 'complete')
                report['comparison'] = comparison
                result = compare_reports(json.dumps(report).encode(), json.dumps(report).encode())
                self.assertEqual(result['status'], 'incomparable' if options else 'comparable')
                if options.get('max_http_body_bytes') == 10:
                    self.assertTrue(report['capture']['body_truncated'])
                    absent = [f for f in report['findings'] if f.get('id', '').startswith('site.meta.description')]
                    self.assertTrue(absent)
                    self.assertTrue(all(f['status'] == 'unknown' for f in absent))
                if not options:
                    self.assertNotIn('execution', report)

    def test_repo_omitted_forwarding_and_mcp_default(self):
        from seo_agent_suite import mcp_server
        module = cli.load_script('repo_seo_baseline.py')
        seen = []
        def main():
            seen.append(list(sys.argv))
            print(json.dumps({'root': '.', 'errors': []}))
            return 0
        class FakeMCP:
            def __init__(self, *args, **kwargs):
                self.tools = {}
            def tool(self):
                def register(function):
                    self.tools[function.__name__] = function
                    return function
                return register
        with patch.object(module, 'main', side_effect=main):
            for limit in (None, 0, 32):
                args = ['repo', '--root', '.', '--json']
                if limit is not None:
                    args += ['--max-input-bytes', str(limit)]
                invoke(args)
                self.assertEqual(seen[-1], ['repo_seo_baseline.py', '--root=.', '--json'] +
                                 ([] if limit is None else ['--max-input-bytes', str(limit)]))
            with patch.object(mcp_server, '_require_mcp', return_value=FakeMCP):
                server = mcp_server.build_server()
            report = json.loads(server.tools['repo_baseline'](root='.'))
            self.assertEqual(report['exit_code'], 0)
            self.assertNotIn('--max-input-bytes', seen[-1])

    def test_repo_preserves_dash_prefixed_paths(self):
        module = cli.load_script('repo_seo_baseline.py')
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch.object(
            module, 'run_cmd', return_value={'status': 'skipped'}
        ), patch.object(socket, 'socket', side_effect=AssertionError('network forbidden')):
            root = Path('-website')
            root.mkdir()
            (root / 'README.md').write_text('# Example\n', encoding='utf-8')
            config = Path('--project.yaml')
            config.write_text('discoverability:\n  name: Example\n', encoding='utf-8')
            for command in ('repo-baseline', 'repo'):
                for yaml in (False, True):
                    with self.subTest(command=command, yaml=yaml):
                        args = ['--root=-website', '--json']
                        if yaml:
                            args.append('--project-yaml=--project.yaml')
                        with patch.object(sys, 'argv', ['repo_seo_baseline.py', *args]), redirect_stdout(io.StringIO()) as out:
                            expected_code = module.main()
                            expected = json.loads(out.getvalue())
                        code, actual = invoke([command, *args])
                        self.assertEqual(code, expected_code)
                        self.assertEqual(without_time(actual), without_time(expected))
                        self.assertEqual(actual['root'], str(root.resolve()))
                        if yaml:
                            self.assertEqual(actual['shipwise']['project_yaml'], str(config.resolve()))

    def test_repo_direct_parity_siblings_and_aliases(self):
        module = cli.load_script('repo_seo_baseline.py')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'README.md').write_text('# ' + 'x' * 100)
            (root / 'package.json').write_text('{"private": true}')
            (root / 'pyproject.toml').write_text('[project]\nname="tiny"\n')
            (root / 'project.yaml').write_text('discoverability:\n  name: tiny\n')
            for command in ('repo-baseline', 'repo'):
                for limit in (None, 0, 32):
                    with self.subTest(command=command, limit=limit):
                        args = ['--root', tmp, '--project-yaml', str(root / 'project.yaml'), '--json']
                        if limit is not None:
                            args += ['--max-input-bytes', str(limit)]
                        with patch.object(module, 'run_cmd', return_value={'status': 'unavailable', 'reason': 'offline fixture'}), \
                                patch.object(socket, 'socket', side_effect=AssertionError('network forbidden')):
                            code, report = invoke([command] + args)
                            with patch.object(sys, 'argv', ['repo_seo_baseline.py'] + args), redirect_stdout(io.StringIO()) as out:
                                direct_code = module.main()
                            direct = json.loads(out.getvalue())
                        self.assertEqual(code, direct_code)
                        self.assertEqual(without_time(report), without_time(direct))
                        if limit == 32:
                            self.assertTrue(any('max-input-bytes' in e['reason'] for e in report['errors']))
                            self.assertEqual(report['manifests']['python']['name'], 'tiny')
                        if limit == 0:
                            self.assertEqual(code, 1)


def wheel_launchers(venv, platform):
    if platform == 'nt':
        return venv / 'Scripts/python.exe', venv / 'Scripts/seo-agent.exe'
    return venv / 'bin/python', venv / 'bin/seo-agent'


class InstalledWheelLimitTests(unittest.TestCase):
    def test_wheel_launchers_match_installed_layouts(self):
        for root, platform, expected in (
            (PureWindowsPath('C:/fixture with spaces/env'), 'nt',
             ('Scripts/python.exe', 'Scripts/seo-agent.exe')),
            (PurePosixPath('/fixture with spaces/env'), 'posix',
             ('bin/python', 'bin/seo-agent')),
        ):
            with self.subTest(platform=platform):
                self.assertEqual(wheel_launchers(root, platform), tuple(root / name for name in expected))

    def test_installed_wheel_outside_checkout(self):
        # Build in disposable source and install only into a disposable venv.
        with tempfile.TemporaryDirectory(prefix='seo-cli-limits-') as tmp:
            tmp = Path(tmp)
            source = tmp / 'source'
            shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns('.git', '__pycache__', '*.pyc', 'build', 'dist', '*.egg-info'))
            wheels = tmp / 'wheels'
            wheels.mkdir()
            def run(args, **kwargs):
                result = subprocess.run(args, capture_output=True, text=True, check=False, **kwargs)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result
            run([sys.executable, '-c', 'import setuptools.build_meta as b; b.build_wheel(' + repr(str(wheels)) + ')'], cwd=source)
            run([sys.executable, '-m', 'venv', str(tmp / 'venv')])
            python, console = wheel_launchers(tmp / 'venv', os.name)
            run([str(python), '-m', 'pip', 'install', '--no-deps', '--no-index', str(next(wheels.glob('*.whl')))], cwd=tmp)
            run([str(console), 'doctor'], cwd=tmp)
            probe = '\n'.join([
                'import runpy, unittest',
                'from seo_agent_suite import cli, mcp_server',
                'from seo_agent_suite.paths import load_script',
                'for module in (cli, mcp_server, load_script("site_meta_audit.py"), load_script("repo_seo_baseline.py")):',
                '    assert ' + repr(str(tmp / 'venv')) + ' in module.__file__, module.__file__',
                'ns = runpy.run_path(' + repr(str(Path(__file__).resolve())) + ')',
                'suite = unittest.defaultTestLoader.loadTestsFromTestCase(ns["CollectorLimitTests"])',
                'ns = runpy.run_path(' + repr(str(ROOT / 'tests/test_comparison_metadata.py')) + ')',
                'suite.addTest(ns["ComparisonContractTests"]("test_24_actual_cli_and_registered_mcp_wrapper_have_identical_blocks"))',
                'assert unittest.TextTestRunner().run(suite).wasSuccessful()',
            ])
            run([str(python), '-I', '-c', probe], cwd=tmp)
            for command, flag in [('site-meta', '--max-http-attempts'), ('site', '--max-http-body-bytes')]:
                result = subprocess.run([str(console), command, URL, flag, '0', '--json'], cwd=tmp, capture_output=True, text=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(json.loads(result.stdout)['comparison']['scope']['configuration_status'], 'unknown')
            target = tmp / '-target'
            target.mkdir()
            (target / 'README.md').write_text('# demo\n')
            # Real console entrypoint, with optional command-line providers disabled.
            env = {**os.environ, 'PATH': '', 'PYTHONPATH': ''}
            for command in ('repo-baseline', 'repo'):
                result = subprocess.run([str(console), command, '--root=-target',
                                         '--max-input-bytes', '0', '--json'],
                                        cwd=tmp, env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertTrue(any('max-input-bytes' in e['reason']
                                    for e in json.loads(result.stdout)['errors']))
            for command, flag in [('repo', '--max-input-bytes'), ('site-meta', '--max-http-body-bytes')]:
                args = [str(console), command] + ([URL] if command == 'site-meta' else []) + [flag, '-1']
                result = subprocess.run(args, cwd=tmp, capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn('Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
