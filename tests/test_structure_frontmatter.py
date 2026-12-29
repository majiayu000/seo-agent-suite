"""The skill contract checker must find a fence line, not a substring."""
from contextlib import redirect_stdout
import io
import unittest
from unittest.mock import patch

from test_structure import ROOT, parse_frontmatter


class SkillFrontmatterFenceTests(unittest.TestCase):
    path = ROOT / "skills" / "sample" / "SKILL.md"

    def parse(self, content):
        with patch.object(type(self.path), "read_text", return_value=content):
            return parse_frontmatter(self.path)

    def test_dashes_in_description_do_not_hide_a_later_name(self):
        data = self.parse("---\ndescription: Audit A---B\nname: sample\n---\n# Body\n")
        self.assertEqual(data, {"description": "Audit A---B", "name": "sample"})

    def test_inline_dashes_are_not_a_closing_fence(self):
        for ending in ("description: Audit---offline", "description: Audit\n---not-a-fence"):
            with self.subTest(ending=ending), redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    self.parse("---\nname: sample\n" + ending + "\n")
                self.assertEqual(error.exception.code, 1)
