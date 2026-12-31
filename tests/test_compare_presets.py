"""Black-box tests for the read-only preset comparison CLI (no device needed)."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "compare_presets.py"
SAMPLE = ROOT / "presets" / "minimal-home" / "setup.json"


class ComparePresetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.left = self.root / "left" / "minimal-home" / "setup.json"
        self.right = self.root / "right" / "minimal-home" / "setup.json"
        self.original = json.loads(SAMPLE.read_text(encoding="utf-8"))
        self.write(self.left, self.original)
        self.write(self.right, self.original)

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def run_cli(self, left=None, right=None):
        return subprocess.run(
            [sys.executable, "-B", str(CLI), str(left or self.left), str(right or self.right)],
            cwd=self.root, capture_output=True, text=True, check=False,
        )

    def success(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_identical_and_order_of_object_keys(self):
        self.right.write_text(json.dumps(self.original, sort_keys=True, indent=4), encoding="utf-8")
        self.assertEqual(self.success(), [])

    def test_metadata_parameters_safety_and_nested_step_fields(self):
        new = copy.deepcopy(self.original)
        new["title"] = "Alternative home"
        new["parameters"]["keep_on_home_roles"]["default"][0] = "mail"
        new["safety"]["default_app_cleanup"] = "none"
        new["steps"][0]["verify"]["assertion"] = "Confirm the window is visible."
        self.write(self.right, new)
        snapshots = (self.left.read_bytes(), self.right.read_bytes())
        orig = self.original
        expected = [
            (["parameters", "keep_on_home_roles", "default", 0], "phone", "mail"),
            (["safety", "default_app_cleanup"], "remove-from-home-screen", "none"),
            (["steps", orig["steps"][0]["id"], "verify", "assertion"],
             orig["steps"][0]["verify"]["assertion"], new["steps"][0]["verify"]["assertion"]),
            (["title"], orig["title"], new["title"]),
        ]
        self.assertEqual(self.success(), [
            {"op": "replace", "path": path, "before": old, "after": after}
            for path, old, after in expected
        ])
        self.assertEqual((self.left.read_bytes(), self.right.read_bytes()), snapshots)
        # Different serialization of both inputs does not change stdout bytes.
        baseline = self.run_cli().stdout
        for path, data in ((self.left, orig), (self.right, new)):
            path.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        self.assertEqual(self.run_cli().stdout, baseline)

    def test_steps_reorder_is_one_change_without_noisy_field_edits(self):
        new = copy.deepcopy(self.original)
        new["steps"].reverse()
        self.write(self.right, new)
        ids = [s["id"] for s in self.original["steps"]]
        self.assertEqual(self.success(), [
            {"op": "order", "path": ["steps"], "before": ids, "after": ids[::-1]},
        ])

    def test_add_remove_step_and_optional_fields(self):
        new = copy.deepcopy(self.original)
        removed = new["steps"].pop()
        added = dict(removed, id="additional-checkpoint")
        new["steps"].append(added)
        author = new.pop("author")
        new["parameters"]["extra.pref/1"] = {
            "type": "boolean", "description": "An optional preference.", "default": False,
        }
        self.write(self.right, new)
        changes = self.success()
        self.assertEqual(len(changes), 5)
        self.assertIn({"op": "remove", "path": ["author"], "before": author}, changes)
        self.assertIn({"op": "add", "path": ["parameters", "extra.pref/1"],
                       "after": new["parameters"]["extra.pref/1"]}, changes)
        self.assertIn({"op": "remove", "path": ["steps", removed["id"]], "before": removed}, changes)
        self.assertIn({"op": "add", "path": ["steps", added["id"]], "after": added}, changes)
        self.assertIn({"op": "order", "path": ["steps"],
                       "before": [s["id"] for s in self.original["steps"]],
                       "after": [s["id"] for s in new["steps"]]}, changes)

    def test_missing_value_is_not_null_and_boolean_is_not_integer(self):
        old = copy.deepcopy(self.original)
        old["steps"][0]["params"]["sample"] = [True]
        new = copy.deepcopy(old)
        new["steps"][0]["params"]["sample"] = [1, None]
        self.write(self.left, old)
        self.write(self.right, new)
        changes = self.success()
        prefix = ["steps", old["steps"][0]["id"], "params", "sample"]
        self.assertEqual(len(changes), 2)
        self.assertEqual(changes[0]["path"], prefix + [0])
        self.assertEqual(changes[0]["op"], "replace")
        self.assertIs(changes[0]["before"], True)
        self.assertIs(type(changes[0]["after"]), int)
        self.assertEqual(changes[1], {"op": "add", "path": prefix + [1], "after": None})

    def test_invalid_manifest_on_either_side(self):
        for path in (self.left, self.right):
            with self.subTest(path=path):
                bad = copy.deepcopy(self.original)
                bad["safety"]["allow_app_deletion"] = True
                self.write(path, bad)
                result = self.run_cli()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertIn(str(path), result.stderr)
                self.assertIn("allow_app_deletion", result.stderr)
                self.write(path, self.original)

    def test_missing_file_and_malformed_json_report_both_inputs(self):
        self.left.unlink()
        self.right.write_text("{bad", encoding="utf-8")
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn(str(self.left), result.stderr)
        self.assertIn(str(self.right), result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_unhashable_field_rejected_without_traceback(self):
        bad = copy.deepcopy(self.original)
        bad["steps"][0]["action"] = []
        self.write(self.right, bad)
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("invalid manifest", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_folder_id_check_reuses_validator_convention(self):
        path = self.root / "wrong-id" / "setup.json"
        self.write(path, self.original)
        result = self.run_cli(right=path)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("does not match manifest id", result.stderr)


if __name__ == "__main__":
    unittest.main()
