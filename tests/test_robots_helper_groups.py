"""Offline checks for the literal-prefix robots helper's rule precedence."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from public_http import robots_path_allowed


class RobotsHelperGroupsTests(unittest.TestCase):
    def check_both_orders(self, first, second, expected):
        for body in (first + "\n" + second, second + "\n" + first):
            for path, allowed in expected.items():
                with self.subTest(body=body, path=path):
                    self.assertIs(robots_path_allowed(body, path, user_agent="DemoBot/1.0"), allowed)

    def test_repeated_specific_groups(self):
        self.check_both_orders("User-agent: DemoBot\nDisallow: /one",
                               "User-agent: demobot\nDisallow: /two",
                               {"/one/x": False, "/two/x": False, "/three": True})

    def test_repeated_fallback_groups(self):
        self.check_both_orders("User-agent: *\nDisallow: /one",
                               "User-agent: *\nDisallow: /two",
                               {"/one": False, "/two": False, "/three": True})

    def test_specific_group_wins_over_fallback_or_shorter_match(self):
        for other in ("*", "Demo", "OtherBot"):
            with self.subTest(other=other):
                self.check_both_orders(f"User-agent: {other}\nDisallow: /",
                                       "User-agent: DemoBot\nDisallow: /specific",
                                       {"/specific": False, "/else": True})

    def test_longest_rule_wins_with_allow_on_ties(self):
        self.check_both_orders("User-agent: DemoBot\nDisallow: /docs",
                               "User-agent: DemoBot\nAllow: /docs\nDisallow: /docs/private",
                               {"/docs": True, "/docs/faq": True, "/docs/private/x": False})
