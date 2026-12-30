"""Keep the optional v1 server dependency within its supported SDK major."""

from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(find_spec("packaging"), "optional PEP 508 parser not installed")
class McpDependencyRangeTests(unittest.TestCase):
    def test_optional_extra_admits_v1_but_excludes_incompatible_majors(self):
        from packaging.requirements import Requirement

        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        requirements = map(Requirement, project["project"]["optional-dependencies"]["mcp"])
        sdk, = (requirement for requirement in requirements if requirement.name == "mcp")
        self.assertEqual(project["project"]["dependencies"], [])
        for version in ("1.3.0", "1.29.0", "1.29.1"):
            with self.subTest(version=version):
                self.assertIn(version, sdk.specifier)
        for version in ("1.2.1", "2.0.0", "2.4.1", "3.0.0"):
            with self.subTest(version=version):
                self.assertNotIn(version, sdk.specifier)


if __name__ == "__main__":
    unittest.main()
