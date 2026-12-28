"""Offline CLI regressions for incomplete community-file discovery."""
import errno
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


class CommunityFileDiscoveryErrors(unittest.TestCase):
    def audit(self, *, directory_error=None, stat_errors=(), root_readme=False,
              documents=True, missing_docs=False, shipwise=True):
        repo = load_script("repo_seo_baseline.py")
        root = Path("/synthetic/community")
        project = root / "project.yaml"
        files = {root / "LICENSE": "license", project: "discoverability:\n  description: Example\n"}
        folders = {root, root / ".github", root / "docs", root / "docs/README-directory"}
        if documents:
            files.update({root / "docs/README.md": "# Example",
                          root / "docs/SUPPORT.md": "support",
                          root / "docs/SECURITY.md": "security"})
        if root_readme:
            files[root / "ReadMe.TXT"] = "# Sibling"
        # Neither an image nor a directory named README is eligible.
        files[root / "docs/README.png"] = "image"
        if missing_docs:
            files = {p: v for p, v in files.items() if root / "docs" not in p.parents}
            folders = {p for p in folders if root / "docs" not in p.parents and p != root / "docs"}
        failed_directory = root / directory_error if directory_error is not None else None
        failed_stats = {root / p for p in stat_errors}

        def entries(directory):
            p = Path(directory)
            if p == failed_directory:
                raise PermissionError(errno.EACCES, "synthetic denied", str(p))
            if p not in folders:
                error = NotADirectoryError if p in files else FileNotFoundError
                raise error(str(p))
            return sorted(x for x in folders | files.keys() if x.parent == p)

        def getstat(p, *args, **kwargs):
            if p in failed_stats:
                raise PermissionError(errno.EACCES, "synthetic denied", str(p))
            if p in folders:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_size=0)
            if p in files:
                return SimpleNamespace(st_mode=stat.S_IFREG, st_size=len(files[p]))
            raise FileNotFoundError(errno.ENOENT, "synthetic absent", str(p))

        class Scan:
            def __init__(self, paths):
                self.entries = iter(SimpleNamespace(name=p.name) for p in paths)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def __iter__(self):
                return self.entries

        stdout = io.StringIO()
        with ExitStack() as ctx:
            for obj, name, value in (
                (cli, "load_script", lambda _: repo),
                (repo, "collect_manifests", lambda *a: {"npm": [], "errors": []}),
                (repo, "run_cmd", lambda *a, **k: {"status": "skipped", "reason": "fixture"}),
                (repo.os, "listdir", lambda p: [x.name for x in entries(p)]),
                (repo.os, "scandir", lambda p: Scan(entries(p))),
                (Path, "resolve", lambda p: p),
                (Path, "is_dir", lambda p: p in folders),
                (Path, "stat", getstat),
                (Path, "read_text", lambda p, *a, **k: files[p]),
            ):
                ctx.enter_context(patch.object(obj, name, value))
            ctx.enter_context(redirect_stdout(stdout))
            args = ["repo", "--root", str(root), "--json"]
            if shipwise:
                args += ["--project-yaml", str(project)]
            code = cli.main(args)
        report = json.loads(stdout.getvalue())
        self.assertNotIn(str(Path("docs/README.png")), [item["path"] for item in report["readmes"]])
        return code, report

    def test_inaccessible_directory_is_unknown_not_missing(self):
        for folder in ("docs", ".github", "."):
            for sibling in (False, True):
                for shipwise in (False, True):
                    with self.subTest(folder=folder, sibling=sibling, shipwise=shipwise):
                        code, report = self.audit(directory_error=folder, root_readme=sibling, shipwise=shipwise)
                        self.assertEqual((code, report["status"]), (1, "error"))
                        community = report["community_files"]
                        readme_present = folder != "docs" or sibling
                        self.assertIs(community["readme"], True if readme_present else None)
                        self.assertIs(community["security"], None if folder == "docs" else True)
                        self.assertIs(community["support"], None if folder == "docs" else True)
                        self.assertIs(community["license"], None if folder == "." else True)
                        self.assertEqual(len(report["errors"]), 1)
                        error = report["errors"][0]
                        self.assertEqual((error["surface"], error["reason_code"], error["path"]),
                                         ("community", "community_file_discovery_error", str(Path(folder))))
                        self.assertIn("readme", error["checks"])
                        self.assertEqual("license" in error["checks"], folder == ".")
                        ids = {f["id"] for f in report["findings"]}
                        for key in ("readme", "license", "security", "support", "contributing"):
                            self.assertNotIn(f"repo.community.{key}.missing", ids)
                        self.assertNotIn("repo.readme.missing", ids)
                        self.assertEqual(bool(report["readmes"]), readme_present)
                        if shipwise:
                            checks = report["shipwise"]["checks"]
                            self.assertEqual(checks["readme"]["status"], "ok" if readme_present else "unknown")
                            self.assertEqual(checks["license"]["status"], "unknown" if folder == "." else "ok")
                            self.assertEqual(checks["support_path"]["status"], "unknown" if folder == "docs" else "ok")

    def test_candidate_stat_errors_keep_other_evidence(self):
        for sibling in (False, True):
            with self.subTest(sibling=sibling):
                code, report = self.audit(root_readme=sibling,
                    stat_errors=("docs/README.md", "docs/SECURITY.md"))
                self.assertEqual(code, 1)
                community = report["community_files"]
                self.assertIs(community["readme"], True if sibling else None)
                self.assertIsNone(community["security"])
                self.assertTrue(community["license"] and community["support"])
                self.assertIs(community["contributing"], False)
                errors = {e["path"]: e["checks"] for e in report["errors"]}
                self.assertEqual(errors, {str(Path("docs/README.md")): ["readme"],
                                          str(Path("docs/SECURITY.md")): ["security"]})
                self.assertEqual(bool(report["readmes"]), sibling)
                self.assertEqual(report["shipwise"]["checks"]["support_path"]["status"], "ok")

    def test_complete_controls_preserve_boolean_contract(self):
        code, report = self.audit()
        self.assertEqual((code, report["errors"]), (0, []))
        self.assertEqual(report["readmes"][0]["path"], str(Path("docs/README.md")))
        self.assertTrue(report["community_files"]["readme"])
        self.assertTrue(report["community_files"]["support"])
        self.assertNotIn("community_file_errors", report["community_files"])
        for missing_directory in (False, True):
            code, report = self.audit(documents=False, missing_docs=missing_directory, shipwise=False)
            self.assertEqual((code, report["errors"]), (0, []))
            self.assertIs(report["community_files"]["readme"], False)
            self.assertIs(report["community_files"]["support"], False)
            self.assertIn("repo.readme.missing", {f["id"] for f in report["findings"]})
