"""Keep the operator's paper rehearsal aligned with the bundled preset (no device)."""

import copy
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "workflows/run-preset.md"
sys.path.insert(0, str(ROOT / "scripts"))
import validate_setup


class RunPresetDocsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = DOC.read_text(encoding="utf-8")
        cls.example = cls.doc.split("## 5. Worked example: Calm Notifications\n", 1)[-1]
        cls.manifest = json.loads(
            (ROOT / "presets/calm-notifications/setup.json").read_text(encoding="utf-8")
        )

    def test_workflow_structure(self):
        headings = re.findall(r"^#{2,3} (.+)$", self.doc, flags=re.MULTILINE)
        required = [
            "1. Validate the manifest", "2. Preflight & parameter resolution",
            "Parameter decisions", "3. Step execution loop", "Checkpoint decisions",
            "4. Final report", "Rollback decisions", "5. Worked example: Calm Notifications",
        ]
        for title in required:
            self.assertEqual(headings.count(title), 1, title)
        self.assertEqual([h for h in headings if h in required], required)

    def test_override_example_validates_with_the_linked_preset(self):
        self.assertIn("(../presets/calm-notifications/setup.json)", self.example)
        blocks = re.findall(r"^```json\n(.*?)\n```$", self.example, flags=re.MULTILINE | re.DOTALL)
        self.assertEqual(len(blocks), 1, "Expected one parameter override example")
        overrides = json.loads(blocks[0])
        self.assertIsInstance(overrides, dict)
        self.assertTrue(overrides, "Show an override as well as defaults")
        resolved = copy.deepcopy(self.manifest)
        params = resolved["parameters"]
        self.assertTrue(set(overrides) < set(params), "Use only declared keys and leave a default")
        for key, value in overrides.items():
            self.assertNotEqual(value, params[key]["default"], key)
            params[key]["default"] = value
        self.assertEqual(validate_setup.validate_manifest(resolved), [])
        for key in set(params) - set(overrides):
            literal = json.dumps(params[key]["default"])
            self.assertIn(f"`{key}` is `{literal}`", self.example)

    def test_rehearsal_lists_real_steps_and_postconditions_in_order(self):
        rows = [line.strip("|").split("|") for line in self.example.splitlines()
                if line.startswith("| `")]
        steps = self.manifest["steps"]
        self.assertEqual(len(rows), len(steps))
        for row, step in zip(rows, steps):
            with self.subTest(step=step["id"]):
                self.assertEqual(len(row), 3)
                name, expected, decision = (cell.strip() for cell in row)
                self.assertEqual(name, f"`{step['id']}`")
                self.assertEqual(expected, step["expected_state"]["value"])
                self.assertTrue(decision)
                if step["requires_confirmation"]:
                    self.assertRegex(decision.lower(), r"\b(ask|confirm)\b")


if __name__ == "__main__":
    unittest.main()
