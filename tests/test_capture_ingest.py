import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from capture_ingest import DRAFT_ID, ingest_capture
from redaction_policy import PolicyBlocked
from studio_manifest import canonical_json, validate, schema_errors, schema_document
from validate_setup import validate_manifest

FIXTURES = ROOT / "tests" / "fixtures" / "capture"

def fixture(name="synthetic"):
    return json.loads((FIXTURES / (name + ".json")).read_text(encoding="utf-8"))

class CaptureIngestTests(unittest.TestCase):
    def test_all_supported_areas_produce_actual_validated_manifest(self):
        source = fixture()
        before = canonical_json(source)
        draft, audit = ingest_capture(source)
        self.assertEqual(validate_manifest(draft), [])
        self.assertEqual(schema_errors(draft, schema_document()), [])
        self.assertEqual(validate(draft, expected_id=DRAFT_ID), [])
        self.assertEqual(audit["status"], "pass")
        self.assertEqual(audit["counts"], {"abstract_settings": 15, "screens": 5})
        self.assertEqual(draft["id"], DRAFT_ID)
        self.assertEqual(draft["ios_versions"], ["26.2"])
        self.assertIs(draft["safety"]["allow_app_deletion"], False)
        self.assertIs(draft["safety"]["requires_preflight_plan"], True)
        self.assertIs(draft["safety"]["stop_on_auth_prompt"], True)
        self.assertIs(draft["safety"]["privacy_redacted"], True)
        self.assertEqual(draft["steps"][0]["action"], "verify_window")
        self.assertEqual(draft["steps"][0]["params"]["bundle_id"], "com.apple.ScreenContinuity")
        self.assertEqual(draft["steps"][-1]["phase"], "verify")
        self.assertEqual(len(draft["steps"]), 17)
        self.assertEqual(canonical_json(source), before)
        for item in draft["steps"]:
            self.assertNotEqual(item["risk"], "destructive")
            self.assertNotEqual(item["action"], "move_to_app_library")
            if item["action"] in ("select_option", "toggle_switch"):
                self.assertEqual(item["risk"], "requires_confirmation")
                self.assertIs(item["requires_confirmation"], True)
                self.assertIn("actual prior value", item["rollback"])

    def test_capture_order_and_category_order_are_deterministic(self):
        left = fixture()
        right = copy.deepcopy(left)
        right["screens"].reverse()
        for screen in right["screens"]:
            screen["settings"] = dict(reversed(list(screen["settings"].items())))
            for value in screen["settings"].values():
                if isinstance(value, list):
                    value.reverse()
        self.assertEqual(canonical_json(ingest_capture(left)), canonical_json(ingest_capture(right)))

    def test_private_fields_are_dropped_and_report_contains_only_categories(self):
        draft, report = ingest_capture(fixture("omissions"))
        self.assertEqual(report["status"], "warn")
        self.assertEqual(report["findings"], [{"severity": "warn", "category": "private-field-omitted", "count": 4}])
        self.assertNotIn(b"SYNTHETIC-DISCARD", canonical_json([draft, report]))
        self.assertNotIn(b"private_focus_name", canonical_json([draft, report]))
        self.assertEqual(validate(draft, expected_id=DRAFT_ID), [])

    def test_invalid_types_duplicates_unknown_and_protected_do_not_emit_draft(self):
        cases = [fixture("protected"), [], {}, {"capture_version": True, "ios_version": "18.4", "screens": []}]
        for field, value in (("pages", True), ("pages", 100), ("dock_roles", ["phone", "phone"]),
                             ("widget_usage", "unknown-sample"), ("private_unknown", "synthetic-content")):
            changed = fixture()
            changed["screens"][0]["settings"][field] = value
            cases.append(changed)
        changed = fixture()
        changed["screens"][1] = copy.deepcopy(changed["screens"][0])
        cases.append(changed)
        for changed in cases:
            with self.subTest(kind=type(changed).__name__):
                with self.assertRaises(PolicyBlocked) as caught:
                    ingest_capture(changed)
                self.assertEqual(caught.exception.report["status"], "block")
                self.assertNotIn("synthetic-content", str(caught.exception.report))

    def test_mutation_proposals_match_known_settings_and_manual_items_stay_manual(self):
        draft, _ = ingest_capture(fixture())
        rows = {s["id"]: s for s in draft["steps"]}
        self.assertEqual(rows["review-notifications-show-previews"]["params"], {"option": "When Unlocked"})
        self.assertEqual(rows["review-display-color-filter"]["params"], {"filter": "Grayscale", "state": "on"})
        self.assertEqual(rows["check-screen-time-downtime-enabled"]["action"], "ask_user")
        self.assertEqual(rows["check-home-screen-off-home-categories"]["action"], "ask_user")
        self.assertEqual(rows["check-display-auto-brightness"]["action"], "ask_user")

if __name__ == "__main__":
    unittest.main()
