"""Exercise the manifest validator using an inert, minimal preflight fixture."""

import copy
import io
import json
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "validator"
sys.path.insert(0, str(ROOT / "scripts"))
import validate_setup


class ValidateSetupEdgeCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.control = json.loads((FIXTURES / "preflight.json").read_text(encoding="utf-8"))
        schema = ROOT / "schema" / "ios-setup.schema.json"
        cls.props = json.loads(schema.read_text(encoding="utf-8"))["properties"]

    def manifest_with(self, path, value):
        """Change just one field in a fresh copy of the valid fixture."""
        data = copy.deepcopy(self.control)
        parent = data
        for key in path[:-1]:
            parent = parent[key]
        parent[path[-1]] = value
        return data

    def errors_with(self, path, value):
        return validate_setup.validate_manifest(self.manifest_with(path, value))

    def assert_rejected(self, path, value, diagnostic):
        with self.subTest(path=path, value=value):
            errors = self.errors_with(path, value)
            self.assertEqual(len(errors), 1, errors)
            self.assertTrue(errors[0].startswith(diagnostic), errors)

    def test_valid_fixture_and_malformed_json_cli(self):
        self.assertEqual(validate_setup.validate_file(FIXTURES / "preflight.json"), (True, []))
        broken = FIXTURES / "truncated.json.invalid"
        with self.assertRaises(json.JSONDecodeError):
            json.loads(broken.read_text(encoding="utf-8"))
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(validate_setup.main([str(broken)]), 1)
        self.assertIn("FAIL " + str(broken), err.getvalue())
        self.assertIn("Failed to parse JSON:", err.getvalue())

    def test_schema_enum_members_are_accepted(self):
        for category in self.props["category"]["enum"]:
            with self.subTest(category=category):
                self.assertEqual(self.errors_with(("category",), category), [])
        cleanup_options = self.props["safety"]["properties"]["default_app_cleanup"]["enum"]
        for cleanup in cleanup_options:
            with self.subTest(cleanup=cleanup):
                self.assertEqual(self.errors_with(("safety", "default_app_cleanup"), cleanup), [])
        cap_field = self.props["driver_requirements"]["properties"]["capabilities"]
        for cap in cap_field["items"]["enum"]:
            with self.subTest(capability=cap):
                required = ["window_targeting"]
                if cap not in required:
                    required.append(cap)
                self.assertEqual(self.errors_with(("driver_requirements", "capabilities"), required), [])

    def test_unknown_enum_values_and_empty_or_duplicate_capabilities(self):
        for path, value, diagnostic in [
            (("category",), "", "category must be one of"),
            (("safety", "default_app_cleanup"), "archive", "safety.default_app_cleanup must be one of"),
            (("driver_requirements", "capabilities"), [], "driver_requirements.capabilities must be a non-empty list"),
            (("driver_requirements", "capabilities"), ["window_targeting", "other"], "Invalid driver capabilities: other"),
            (("driver_requirements", "capabilities"), ["window_targeting"] * 2, "driver_requirements.capabilities must not contain duplicates"),
            (("parameters", "sample", "type"), "float", "parameters.sample.type must be one of"),
        ]:
            self.assert_rejected(path, value, diagnostic)

    def test_non_string_enums_produce_cli_diagnostics(self):
        cases = [
            (("category",), "category must be one of"),
            (("safety", "default_app_cleanup"), "safety.default_app_cleanup must be one of"),
            (("driver_requirements", "capabilities", 0), "Invalid driver capabilities:"),
            (("parameters", "sample", "type"), "parameters.sample.type must be one of"),
            (("steps", 0, "phase"), "steps[0].phase must be one of"),
            (("steps", 0, "risk"), "steps[0].risk must be one of"),
            (("steps", 0, "target", "surface"), "steps[0].target.surface must be one of"),
            (("steps", 0, "action"), "steps[0].action must be one of"),
            (("steps", 0, "expected_state", "kind"), "steps[0].expected_state.kind is invalid"),
            (("steps", 0, "verify", "method"), "steps[0].verify.method is invalid"),
            (("steps", 0, "on_mismatch"), "steps[0].on_mismatch must be one of"),
        ]
        with TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "mutated.json"
            for path, diagnostic in cases:
                for value in ([], {}, None, False, 3):
                    with self.subTest(path=path, value=value):
                        manifest.write_text(json.dumps(self.manifest_with(path, value)), encoding="utf-8")
                        err = io.StringIO()
                        with redirect_stderr(err):
                            self.assertEqual(validate_setup.main([str(manifest)]), 1)
                        output = err.getvalue()
                        self.assertIn(f"FAIL {manifest}\n", output)
                        self.assertIn("  - " + diagnostic, output)
                        self.assertNotIn("Traceback", output)
                        self.assertNotIn("TypeError", output)

    def test_malformed_capability_does_not_mask_duplicate_names(self):
        errors = self.errors_with(("driver_requirements", "capabilities"),
                                  ["window_targeting", {}, "window_targeting"])
        self.assertEqual(errors, [
            "driver_requirements.capabilities must not contain duplicates",
            "Invalid driver capabilities: {}",
        ])

    def test_parameter_default_types(self):
        cases = {
            "string": ("", 0, "a string"),
            "boolean": (False, 0, "a boolean"),
            "integer": (0, True, "an integer"),
            "string_list": ([], ["valid", 1], "a list of strings"),
        }
        type_property = self.props["parameters"]["additionalProperties"]["properties"]["type"]
        self.assertEqual(set(cases), set(type_property["enum"]))
        for kind, (valid, invalid, expected) in cases.items():
            with self.subTest(kind=kind):
                spec = {"type": kind, "description": "Sample value.", "default": valid}
                self.assertEqual(self.errors_with(("parameters", "sample"), spec), [])
                spec["default"] = invalid
                self.assert_rejected(("parameters", "sample"), spec, "parameters.sample.default must be " + expected)

    def test_wrong_types_and_disallowed_properties(self):
        self.assertEqual(validate_setup.validate_manifest([]), ["Manifest root must be a JSON object"])
        for path, value, diagnostic in [
            (("parameters",), [], "parameters must be an object"),
            (("steps",), [], "steps must be a non-empty list"),
            (("steps", 0, "requires_confirmation"), "false", "steps[0].requires_confirmation must be boolean"),
            (("unexpected",), 0, "Unexpected top-level keys: unexpected"),
            (("steps", 0, "unexpected"), 0, "steps[0] unexpected keys: unexpected"),
            (("steps", 0, "target", "unexpected"), 0, "steps[0].target unexpected keys: unexpected"),
            (("parameters", "sample", "unexpected"), 0, "parameters.sample must contain only"),
        ]:
            self.assert_rejected(path, value, diagnostic)

    def test_text_length_boundaries(self):
        for field in ("title", "summary"):
            low, high = (self.props[field][key] for key in ("minLength", "maxLength"))
            for length in (low - 1, low, high, high + 1):
                with self.subTest(field=field, length=length):
                    errors = self.errors_with((field,), "x" * length)
                    if low <= length <= high:
                        self.assertEqual(errors, [])
                    else:
                        self.assertEqual(errors, [f"{field} must be a string between {low} and {high} characters"])


if __name__ == "__main__":
    unittest.main()
