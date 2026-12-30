"""The plugin's public skill names are a contract, even when the count stays four."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import unittest
from unittest.mock import patch

import test_structure as structure


class SkillInventoryTests(unittest.TestCase):
    def test_count_preserving_renames_fail_the_structure_check(self):
        skill_root = structure.ROOT / "skills"
        skills = sorted(skill_root.glob("*/SKILL.md"))
        original_glob = Path.glob
        original_read = Path.read_text
        for lost in skills:
            # A maintainer renames both the directory and its frontmatter.
            replacement = skill_root / "renamed-skill" / "SKILL.md"
            def glob(path, pattern):
                if path == skill_root and pattern == "*/SKILL.md":
                    return (replacement if p == lost else p for p in skills)
                return original_glob(path, pattern)

            def read(path, *args, **kwargs):
                if path == replacement:
                    return original_read(lost, *args, **kwargs).replace(
                        f"name: {lost.parent.name}\n", "name: renamed-skill\n", 1)
                return original_read(path, *args, **kwargs)

            with self.subTest(lost=lost.parent.name), patch.object(Path, "glob", glob), \
                    patch.object(Path, "read_text", read), patch.object(structure.subprocess, "run"), \
                    redirect_stdout(io.StringIO()) as out:
                with self.assertRaises(SystemExit) as error:
                    structure.main()
                self.assertEqual(error.exception.code, 1)
                self.assertIn(lost.parent.name, out.getvalue())
                self.assertIn("renamed-skill", out.getvalue())
