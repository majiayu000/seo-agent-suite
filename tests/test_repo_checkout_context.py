"""Audit revision, origin and working-tree evidence must describe --root."""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from seo_agent_suite import cli

GIT = shutil.which("git")


@unittest.skipUnless(GIT, "the offline checkout fixture requires git")
class RepoCheckoutContextTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.clean = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.tmp),
                      "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        self.repos = {}
        for name in ("caller", "selected"):
            root = self.tmp / name
            root.mkdir()
            def git(*args):
                return subprocess.check_output([GIT, *args], cwd=root, env=self.clean,
                                               text=True, stderr=subprocess.PIPE).strip()
            git("init", "-b", name)
            (root / "README.md").write_text("# " + name + "\n", encoding="utf-8")
            git("add", "README.md")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                "commit", "-m", name)
            origin = "https://github.com/fixture/" + name + ".git"
            git("remote", "add", "origin", origin)
            self.repos[name] = root, git("rev-parse", "HEAD"), origin

    def audit(self, root, overrides):
        repo = cli.load_script("repo_seo_baseline.py")
        with patch.dict(os.environ, {**self.clean, **overrides}, clear=True), \
                patch.object(repo.shutil, "which", side_effect=lambda exe: GIT if exe == "git" else None), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["repo-baseline", "--root", str(root), "--json"]), 0)
        return json.loads(output.getvalue())

    def test_caller_checkout_does_not_supply_selected_revision_status_or_origin(self):
        caller = self.repos["caller"][0]
        root, head, origin = self.repos["selected"]
        (caller / "caller-only.txt").touch()
        (root / "selected-only.txt").touch()
        selectors = {"GIT_DIR": str(caller / ".git"), "GIT_WORK_TREE": str(caller)}
        report = self.audit(root, selectors)
        self.assertEqual(report["target"]["id"], str(root))
        self.assertEqual(report["readmes"][0]["first_heading"], "# selected")
        self.assertEqual(report["git"]["head"]["stdout"], head)
        self.assertEqual(report["git"]["remote"]["stdout"], origin)
        self.assertIn("selected-only.txt", report["git"]["status"]["stdout"])
        self.assertNotIn("caller-only.txt", report["git"]["status"]["stdout"])

    def test_export_without_git_keeps_revision_and_origin_unobserved(self):
        root = self.tmp / "export"
        root.mkdir()
        (root / "README.md").write_text("# export\n", encoding="utf-8")
        caller = self.repos["caller"][0]
        selectors = {"GIT_DIR": str(caller / ".git"), "GIT_WORK_TREE": str(caller),
                     "GIT_CEILING_DIRECTORIES": str(self.tmp)}
        report = self.audit(root, selectors)
        for key in ("remote", "head", "status"):
            self.assertEqual(report["git"][key]["status"], "error", key)

    def test_external_index_does_not_fabricate_a_worktree_change(self):
        root = self.repos["selected"][0]
        report = self.audit(root, {"GIT_INDEX_FILE": str(self.tmp / "unrelated-index")})
        self.assertEqual(report["git"]["status"]["stdout"].splitlines(), ["## selected"])


class GitHubViewContextTests(unittest.TestCase):
    def test_gh_view_uses_checkout_not_explicit_caller_repository(self):
        repo = cli.load_script("repo_seo_baseline.py")
        captured = {}

        def fake_run(args, **options):
            # gh's documented GH_REPO selector overrides lookup from cwd.
            child = options.get("env") if options.get("env") is not None else os.environ
            captured.update(child)
            return subprocess.CompletedProcess(args, 0, "{}", "")

        with patch.dict(os.environ, {"GH_REPO": "fixture/caller", "GIT_DIR": "/fixture/caller",
                                    "LANG": "C", "GH_HOST": "example.invalid"}, clear=True), \
                patch.object(repo.shutil, "which", return_value="gh"), \
                patch.object(repo.subprocess, "run", side_effect=fake_run):
            repo.run_cmd(["gh", "repo", "view", "--json", "url"], cwd=Path("/fixture/selected"))
            self.assertEqual(os.environ["GH_REPO"], "fixture/caller")
        self.assertNotIn("GH_REPO", captured)
        self.assertNotIn("GIT_DIR", captured)
        self.assertEqual((captured["LANG"], captured["GH_HOST"]), ("C", "example.invalid"))


if __name__ == "__main__":
    unittest.main()
