"""Portable checks for the manifest schema itself, not for sample manifests."""

import json
import unittest
from pathlib import Path


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schema" / "ios-setup.schema.json"
MANIFEST_FIELDS = (
    "schema_version", "id", "title", "version", "category", "platform",
    "ios_versions", "summary", "safety", "driver_requirements", "parameters", "steps",
)
PLATFORM = {"target_os": "ios", "host_os": "macos", "bridge": "iphone-mirroring"}
SAFETY_FLAGS = {
    "allow_app_deletion": False,
    "requires_preflight_plan": True,
    "stop_on_auth_prompt": True,
    "privacy_redacted": True,
}
CLEANUP_MODES = ("remove-from-home-screen", "keep-in-folders", "none")


class SchemaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    def assert_closed_object(self, node, required):
        self.assertEqual(node["type"], "object")
        self.assertIs(node["additionalProperties"], False)
        self.assertIsInstance(node["required"], list)
        # JSON Schema treats required as unordered; duplicates are not allowed.
        self.assertCountEqual(node["required"], required)
        for field in required:
            self.assertIn(field, node["properties"])

    def test_manifest_shape(self):
        self.assert_closed_object(self.schema, MANIFEST_FIELDS)

    def test_platform_contract(self):
        platform = self.schema["properties"]["platform"]
        self.assert_closed_object(platform, PLATFORM.keys())
        for field, value in PLATFORM.items():
            with self.subTest(field=field):
                self.assertEqual(platform["properties"][field]["const"], value)

    def test_safety_contract(self):
        safety = self.schema["properties"]["safety"]
        self.assert_closed_object(safety, (*SAFETY_FLAGS, "default_app_cleanup"))
        for field, value in SAFETY_FLAGS.items():
            with self.subTest(field=field):
                # JSON 0/1 are not JSON false/true, even though Python compares them equal.
                self.assertIs(safety["properties"][field]["const"], value)
        cleanup = safety["properties"]["default_app_cleanup"]
        self.assertEqual(cleanup["type"], "string")
        self.assertIsInstance(cleanup["enum"], list)
        self.assertCountEqual(cleanup["enum"], CLEANUP_MODES)


if __name__ == "__main__":
    unittest.main()
