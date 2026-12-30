"""Ensure source-distribution users can run the published comparison checks."""
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ComparisonSdistTests(unittest.TestCase):
    def test_sdist_includes_contract_inputs_byte_for_byte(self):
        inputs = sorted((ROOT / "tests/fixtures/comparison_metadata").glob("*.json"))
        inputs.extend(ROOT / "references" / name for name in (
            "comparison-metadata.schema.json", "comparison-metadata-v2.schema.json"))
        self.assertGreater(len(inputs), 2)
        # The sdist also ships tests/test_structure.py; retain its inputs.
        skills = sorted((ROOT / "skills").glob("*/SKILL.md"))
        self.assertEqual(len(skills), 4)
        inputs.extend(skills)
        inputs.extend((ROOT / ".codex-plugin/plugin.json", ROOT / ".agents/plugins/marketplace.json"))
        # The archived README and installed skill instructions point to these
        # guides; the optional browser runbook also invokes its fixture script.
        inputs.extend((ROOT / "references").glob("*.md"))
        inputs.extend((ROOT / "CHANGELOG.md", ROOT / "tests/browser_acceptance.cjs"))
        with tempfile.TemporaryDirectory() as tmp:
            checkout, output = Path(tmp) / "source", Path(tmp) / "dist"
            shutil.copytree(ROOT, checkout, ignore=shutil.ignore_patterns(
                ".git", ".venv", "venv", "node_modules", "__pycache__",
                "*.pyc", "*.egg-info", "build", "dist"))
            output.mkdir()
            subprocess.run([sys.executable, "-c",
                            "from setuptools.build_meta import build_sdist; "
                            "import sys; build_sdist(sys.argv[1])", str(output)],
                           cwd=checkout, capture_output=True, check=True)
            archives = list(output.glob("*.tar.gz"))
            self.assertEqual(len(archives), 1)
            with tarfile.open(archives[0], "r:gz") as archive:
                prefix = archives[0].name.removesuffix(".tar.gz")
                for path in inputs:
                    rel = path.relative_to(ROOT).as_posix()
                    with self.subTest(path=rel):
                        saved = archive.extractfile(f"{prefix}/{rel}")
                        self.assertIsNotNone(saved)
                        self.assertEqual(saved.read(), path.read_bytes())
