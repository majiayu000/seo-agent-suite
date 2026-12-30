"""Contract of the published revision-2 block schema (no network or collectors)."""
import copy
import json
import unittest
from pathlib import Path

try:
    from jsonschema import Draft202012Validator
except ImportError:  # Optional outside CI; not a runtime dependency.
    Draft202012Validator = None

ROOT = Path(__file__).resolve().parents[1]


class PublishedInventoryContractTests(unittest.TestCase):
    def test_schema_pins_each_declared_rule(self):
        schema = json.loads((ROOT / "references/comparison-metadata-v2.schema.json").read_text(encoding="utf-8"))
        declared = schema["properties"]["scope"]["properties"]["rule_ids"]["const"]
        inventory = schema["properties"]["evaluations"]
        slots = [s for clause in inventory.get("allOf", []) for s in clause.get("prefixItems", [])]
        self.assertEqual([s["properties"]["rule_id"]["const"] for s in slots], declared)


@unittest.skipIf(Draft202012Validator is None, "install jsonschema to test the published schema")
class PublishedSchemaTests(unittest.TestCase):
    def test_evaluation_inventory(self):
        schema = json.loads((ROOT / "references/comparison-metadata-v2.schema.json").read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        fixture = ROOT / "tests/fixtures/comparison_metadata/example-complete.comparison.json"
        block = json.loads(fixture.read_text(encoding="utf-8"))
        block["producer"]["ruleset_version"] = "2"
        block["scope"]["method"] = "raw_html_lexical_presence_v2"
        self.assertTrue(validator.is_valid(block))
        rows = block["evaluations"]
        for name, changed in (
            ("duplicate titles", [rows[-1]] * 5),
            ("reordered", [rows[1], rows[0], *rows[2:]]),
            ("missing rule", rows[:-1]),
            ("extra rule", rows + [rows[-1]]),
        ):
            with self.subTest(name=name):
                self.assertFalse(validator.is_valid({**block, "evaluations": changed}))
        invalid = copy.deepcopy(block)
        del invalid["evaluations"][0]["reason"]
        self.assertFalse(validator.is_valid(invalid))
        invalid = copy.deepcopy(block)
        invalid["evaluations"][-1]["unexpected"] = True
        self.assertFalse(validator.is_valid(invalid))

    def test_evaluation_states_are_consistent(self):
        schema = json.loads((ROOT / "references/comparison-metadata-v2.schema.json").read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema)
        fixture = ROOT / "tests/fixtures/comparison_metadata/example-complete.comparison.json"
        block = json.loads(fixture.read_text(encoding="utf-8"))
        block["producer"]["ruleset_version"] = "2"
        block["scope"]["method"] = "raw_html_lexical_presence_v2"
        row = block["evaluations"][0]
        for outcome, completion, reason, valid in (
            ("pass", "complete", "observed_present", True),
            ("fail", "complete", "confirmed_absent", True),
            ("skip", "not_applicable", "non_html", True),
            ("unknown", "incomplete", "body_truncated", True),
            ("pass", "complete", "confirmed_absent", False),
            ("fail", "incomplete", "confirmed_absent", False),
            ("skip", "complete", "non_html", False),
            ("skip", "not_applicable", "page_fetch_error", False),
            ("unknown", "incomplete", "observed_present", False),
            ("unknown", "complete", "missing_capture_evidence", False),
        ):
            with self.subTest(outcome=outcome, completion=completion, reason=reason):
                row.update(outcome=outcome, completion=completion, reason=reason)
                self.assertEqual(validator.is_valid(block), valid)
