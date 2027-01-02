import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from redaction_policy import inspect_capture, audit_preset, stop_categories
from studio_manifest import canonical_json

def bundled():
    return json.loads((ROOT / "presets" / "minimal-home" / "setup.json").read_text())

def capture(screen, settings=None):
    return {"capture_version": 1, "ios_version": "26.2",
            "screens": [{"screen": screen, "settings": settings or {"show_previews": "When Unlocked"}}]}

class RedactionPolicyTests(unittest.TestCase):
    def test_each_protected_screen_family_and_obfuscation_blocks(self):
        examples = {
            "passcode": "Enter Passcode", "face-id": "Face\u200b ID",
            "icloud": "iCloud", "wallet": "Wallet & Apple Pay", "find-my": "Find-My",
            "esim": "e-SIM", "mdm": "VPN & Device Management",
            "erase-reset": "Erase All Content and Settings", "app-deletion": "Delete App",
            "locked-or-paused": "iPhone Mirroring paused",
        }
        for expected, label in examples.items():
            with self.subTest(category=expected):
                report, clean = inspect_capture(capture(label))
                self.assertEqual(report["status"], "block")
                self.assertIsNone(clean)
                self.assertIn(expected, stop_categories(label))
                self.assertIn("protected-" + expected, [row["category"] for row in report["findings"]])
                self.assertNotIn(label, canonical_json(report).decode())
        self.assertEqual(stop_categories("When Unlocked"), ())

    def test_raw_capture_or_file_references_are_refused(self):
        for key in ("screenshot", "ocr_text", "raw_screenshot", "image_data", "photo"):
            value = capture("notifications")
            value["screens"][0][key] = "SYNTHETIC-NOT-A-REAL-IMAGE"
            report, clean = inspect_capture(value)
            self.assertEqual(report["status"], "block")
            self.assertIsNone(clean)
            self.assertIn("raw-capture-forbidden", [row["category"] for row in report["findings"]])
            self.assertNotIn("SYNTHETIC-NOT", str(report))

    def test_residual_pii_is_detected_without_reflecting_values(self):
        samples = [
            ("email-address", "sample" + "@" + "example.invalid"),
            ("phone-or-account-number", "+1" + " 202 555 0100"),
            ("credential", "Bearer " + "SYNTHETIC-PLACEHOLDER"),
            ("network-or-device-identifier", "example" + ".local"),
            ("local-path", "/" + "Users/" + "SYNTHETIC"),
        ]
        for category, value in samples:
            with self.subTest(category=category):
                report, clean = inspect_capture(capture("notifications", {"show_previews": value}))
                self.assertIsNone(clean)
                self.assertEqual(report["status"], "block")
                self.assertIn(category, [row["category"] for row in report["findings"]])
                self.assertNotIn(value, canonical_json(report).decode())
                manifest = bundled()
                manifest["steps"][0]["notes"] = value
                audit = audit_preset(manifest)
                self.assertEqual(audit["status"], "block")
                self.assertIn(category, [row["category"] for row in audit["findings"]])
                self.assertNotIn(value, str(audit))

    def test_actual_presets_allow_safety_stop_references_and_unlocked_option(self):
        for path in (ROOT / "presets").glob("*/setup.json"):
            with self.subTest(name=path.parent.name):
                report = audit_preset(json.loads(path.read_text()))
                self.assertEqual(report["status"], "pass")
        data = bundled()
        data["steps"][0]["target"]["navigation_path"] = ["eSIM"]
        report = audit_preset(data)
        self.assertEqual(report["status"], "block")
        self.assertIn("protected-esim", [row["category"] for row in report["findings"]])

    def test_invalid_manifest_never_echoes_schema_errors_or_private_keys(self):
        data = bundled()
        data["unexpected-SYNTHETIC-MARKER"] = "SYNTHETIC-MARKER"
        report = audit_preset(data)
        self.assertEqual(report["status"], "block")
        self.assertNotIn("SYNTHETIC-MARKER", str(report))
        self.assertEqual(report["findings"], [{"severity": "block", "category": "invalid-preset", "count": 1}])

    def test_block_hidden_actionable_nested_protected_params_and_residual_fields(self):
        data = bundled()
        data["steps"][2]["params"]["option"] = {"next": ["Wallet"]}
        self.assertEqual(audit_preset(data)["status"], "block")
        data = bundled()
        data["steps"][5]["params"]["prompt"] = "Open Wallet"
        self.assertEqual(audit_preset(data)["status"], "block")
        data = bundled()
        data["steps"][2]["params"]["contact_names"] = ["SYNTHETIC-PRIVATE"]
        report = audit_preset(data)
        self.assertEqual(report["status"], "block")
        self.assertNotIn("SYNTHETIC-PRIVATE", str(report))
        self.assertIn("residual-private-field", [row["category"] for row in report["findings"]])

if __name__ == "__main__":
    unittest.main()
