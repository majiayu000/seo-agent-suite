"""Offline JSON/exit regressions for incomplete issue-template discovery."""
import io
import json
import stat
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from seo_agent_suite import cli
from seo_agent_suite.paths import load_script


class IssueTemplateDiscoveryErrors(unittest.TestCase):
    def audit(self, mode, *, shipwise=True, support=False):
        repo = load_script("repo_seo_baseline.py")
        root = Path("/synthetic/project")
        folder = root / ".github" / "ISSUE_TEMPLATE"
        project = root / "project.yaml"
        files = {
            root / "README.md": "# Evidence", root / "LICENSE": "license text",
            project: "discoverability:\n  description: Example\n",
        }
        if support:
            files[root / "SUPPORT.md"] = "support route"
        if mode in {"positive", "partial"}:
            files[folder / "a.md"] = "issue report"
        if mode == "dangling":
            files[folder / "dead.md"] = "dangling link"
        if mode in {"partial", "stat_error"}:
            files[folder / "z.yml"] = "unavailable"

        def children(path):
            return iter(sorted(p for p in files if p.parent == path))

        def iterdir(path):
            if path == folder and mode == "denied":
                raise PermissionError("synthetic enumeration failure")
            if path == folder and mode == "missing":
                raise FileNotFoundError("synthetic missing folder")
            return children(path)

        def getstat(path):
            if path.name == "dead.md":
                raise FileNotFoundError("synthetic dangling link")
            if path.name == "z.yml":
                raise PermissionError("synthetic stat failure")
            return SimpleNamespace(st_mode=stat.S_IFREG, st_size=len(files[path]))

        stdout = io.StringIO()
        with ExitStack() as ctx:
            for obj, name, value in (
                (cli, "load_script", lambda _: repo),
                (repo.os, "walk", lambda *a, **k: []),
                (repo, "run_cmd", lambda *a, **k: {"status": "skipped", "reason": "fixture"}),
                (Path, "resolve", lambda p: p),
                (Path, "is_dir", lambda p: p == root or (p == folder and mode != "missing")),
                (Path, "exists", lambda p: p in files),
                (Path, "is_file", lambda p: p in files and p.name != "dead.md"),
                (Path, "glob", lambda p, pattern: children(p)),
                (Path, "iterdir", iterdir),
                (Path, "stat", getstat),
                (Path, "read_text", lambda p, *a, **k: files[p]),
            ):
                ctx.enter_context(patch.object(obj, name, value))
            ctx.enter_context(redirect_stdout(stdout))
            args = ["repo", "--root", str(root), "--json"]
            if shipwise:
                args.extend(["--project-yaml", str(project)])
            code = cli.main(args)
        return code, json.loads(stdout.getvalue())

    def test_incomplete_discovery_retains_evidence_without_certifying_absence(self):
        for mode, shipwise, support in (
            ("denied", False, False), ("denied", True, False), ("denied", True, True),
            ("stat_error", True, False), ("partial", True, False),
        ):
            with self.subTest(mode=mode, shipwise=shipwise, support=support):
                code, data = self.audit(mode, shipwise=shipwise, support=support)
                self.assertEqual((code, data["status"]), (1, "error"))
                community = data["community_files"]
                self.assertIs(community["issue_templates"], True if mode == "partial" else None)
                self.assertEqual(community["issue_template_candidates"],
                                 [str(Path(".github/ISSUE_TEMPLATE/a.md"))] if mode == "partial" else [])
                (error,) = data["errors"]
                self.assertEqual((error["surface"], error["reason_code"]), ("community", "issue_template_discovery_error"))
                expected_path = Path(".github/ISSUE_TEMPLATE")
                if mode in {"stat_error", "partial"}:
                    expected_path /= "z.yml"
                self.assertEqual(error["path"], str(expected_path))
                self.assertTrue(community["readme"] and community["license"])
                self.assertEqual(data["readmes"][0]["first_heading"], "# Evidence")
                self.assertNotIn("repo.community.issue_templates.missing", [f["id"] for f in data["findings"]])
                if shipwise:
                    self.assertEqual(community, data["shipwise"]["community_files"])
                    checks = data["shipwise"]["checks"]
                    self.assertEqual(checks["issue_templates"]["status"], "ok" if mode == "partial" else "unknown")
                    self.assertEqual(checks["support_path"]["status"], "ok" if support or mode == "partial" else "unknown")

    def test_observed_present_empty_and_missing_keep_boolean_contract(self):
        for mode in ("positive", "empty", "missing", "dangling"):
            with self.subTest(mode=mode):
                code, data = self.audit(mode)
                self.assertEqual((code, data["status"], data["errors"]), (0, "ok", []))
                self.assertIs(data["community_files"]["issue_templates"], mode == "positive")
                self.assertNotIn("issue_template_errors", data["community_files"])
