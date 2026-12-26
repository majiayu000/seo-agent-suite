"""Repository and Shipwise reports should count only supported issue-template filenames."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SUITE = Path(__file__).resolve().parents[1]
FORM = """name: Bug report
description: Describe a problem
body:
  - type: textarea
    id: problem
    attributes:
      label: What happened?
"""


class IssueFormExtensionTests(unittest.TestCase):
    def audit(self, filenames):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Example\n", encoding="utf-8")
            (root / "LICENSE").write_text("Fixture\n", encoding="utf-8")
            project = root / "project.yaml"
            project.write_text("discoverability:\n  description: Example\n", encoding="utf-8")
            folder = root / ".github" / "ISSUE_TEMPLATE"
            folder.mkdir(parents=True)
            for name, content in filenames.items():
                (folder / name).write_text(content, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-m", "seo_agent_suite", "repo", "--root", tmp,
                 "--project-yaml", str(project), "--json"],
                env={**os.environ, "PYTHONPATH": str(SUITE / "src"), "PATH": ""},
                cwd=root, capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def test_unsupported_yaml_suffix_does_not_supply_a_support_route(self):
        report = self.audit({"bug.yaml": FORM, "config.yml": "blank_issues_enabled: true\n"})
        for community in (report["community_files"], report["shipwise"]["community_files"]):
            self.assertFalse(community["issue_templates"])
            self.assertEqual(community["issue_template_candidates"], [])
        for name in ("issue_templates", "support_path"):
            check = report["shipwise"]["checks"][name]
            self.assertEqual((check["status"], check["severity"]), ("error", "warning"))
        self.assertEqual(report["errors"], [])

    def test_only_nonempty_supported_candidates_keep_their_names(self):
        report = self.audit({
            "bug.yaml": FORM, "config.yml": "blank_issues_enabled: true\n",
            "empty.yml": "", "form.yml": FORM, "question.md": "# Question\n",
        })
        community = report["community_files"]
        self.assertTrue(community["issue_templates"])
        expected = [str(Path(".github") / "ISSUE_TEMPLATE" / name)
                    for name in ("form.yml", "question.md")]
        self.assertEqual(community["issue_template_candidates"], expected)
        self.assertEqual(report["shipwise"]["community_files"], community)
        self.assertEqual(report["shipwise"]["checks"]["support_path"]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
