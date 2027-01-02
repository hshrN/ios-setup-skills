import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from capture_ingest import ingest_capture
from execution_plan import build_plan, DryRunAdapter, DryRunOnly, inspect_stop_screen, render_plan
from plan_diff import diff_manifests, render_diff
from redaction_policy import PolicyBlocked
from studio_manifest import canonical_json

def preset(name="minimal-home"):
    return json.loads((ROOT / "presets" / name / "setup.json").read_text())

class ExecutionPlanTests(unittest.TestCase):
    def test_bundled_plan_is_ordered_dry_run_with_all_confirmation_gates(self):
        data = preset()
        before = canonical_json(data)
        plan = build_plan(data)
        self.assertEqual(plan["execution"], "dry_run_only_no_device_changes")
        self.assertEqual(plan["adapter"]["bundle_id"], "com.apple.ScreenContinuity")
        self.assertFalse(plan["adapter"]["live_binding"])
        self.assertFalse(plan["adapter"]["input_dispatch"])
        self.assertFalse(plan["adapter"]["image_capture"])
        self.assertEqual([row["action"] for row in plan["steps"]], [step["action"] for step in data["steps"]])
        self.assertEqual([row["ordinal"] for row in plan["steps"]], list(range(1, 9)))
        self.assertEqual(plan["summary"]["explicit_confirmation_required"], 4)
        self.assertEqual(plan["summary"]["proposed_mutations"], 3)
        self.assertEqual(plan["summary"]["executed"], 0)
        self.assertEqual(plan["summary"]["verified"], 0)
        self.assertFalse(plan["safety"]["allow_app_deletion"])
        for row in plan["steps"]:
            self.assertEqual(row["outcome"], "not_executed")
            self.assertEqual(row["prior_state"], "not_observed")
            self.assertIn("fresh_screen_check_stop_if_protected_unknown_locked_or_paused", row["checkpoints"])
            if row["action"] in ("toggle_switch", "select_option", "move_to_app_library"):
                self.assertTrue(row["explicit_confirmation_required"])
                self.assertIn("record_actual_prior_value_stop_if_unknown_or_already_matching", row["checkpoints"])
            if row["action"] == "move_to_app_library":
                self.assertEqual(row["action_parameters"], {"never_tap": ["Delete App"]})
                self.assertIn("confirm_exact_local_app_list_never_delete_app", row["checkpoints"])
        self.assertEqual(canonical_json(data), before)
        self.assertEqual(canonical_json(plan), canonical_json(build_plan(data)))

    def test_stub_never_binds_observes_applies_verifies_or_rolls_back(self):
        stub = DryRunAdapter()
        for operation in (stub.bind, stub.observe, stub.execute, stub.verify, stub.rollback):
            with self.assertRaises(DryRunOnly):
                operation("SYNTHETIC")
        for value in ("Face ID", "Wallet", "eSIM", "MDM", "Erase", "Private unknown label"):
            self.assertEqual(inspect_stop_screen(value)["status"], "block")
        self.assertEqual(inspect_stop_screen("home-screen")["status"], "pass")

    def test_unrecognized_target_and_parameter_conflict_require_local_review(self):
        data = preset()
        data["steps"][3]["target"]["navigation_path"] = ["SYNTHETIC-PRIVATE-LABEL"]
        plan = build_plan(data)
        self.assertEqual(plan["steps"][3]["disposition"], "blocked_pending_review")
        self.assertNotIn(b"SYNTHETIC-PRIVATE-LABEL", canonical_json(plan))
        data = preset()
        data["parameters"]["newly_downloaded_apps_destination"]["default"] = "Add to Home Screen"
        plan = build_plan(data)
        self.assertIn("parameter_conflict_or_unprojected_value", plan["steps"][3]["review_reasons"])
        self.assertTrue(plan["steps"][3]["explicit_confirmation_required"])
        data = preset()
        data["steps"][3]["expected_state"]["value"] = "Add to Home Screen"
        self.assertIn("postcondition_requires_review", build_plan(data)["steps"][3]["review_reasons"])
        data = preset()
        data["parameters"]["newly_downloaded_apps_destination"]["default"] = "SYNTHETIC-PRIVATE-OPTION"
        plan = build_plan(data)
        self.assertEqual(plan["steps"][3]["disposition"], "blocked_pending_review")
        self.assertNotIn(b"SYNTHETIC-PRIVATE-OPTION", canonical_json(plan))
        data = preset()
        data["parameters"]["newly_downloaded_apps_destination"]["type"] = "integer"
        data["parameters"]["newly_downloaded_apps_destination"]["default"] = 1234
        plan = build_plan(data)
        self.assertEqual(plan["steps"][3]["disposition"], "blocked_pending_review")
        self.assertNotIn(b"1234", canonical_json(plan))
        data = preset()
        data["steps"][4]["params"]["filter"] = "Grayscale"
        self.assertEqual(build_plan(data)["steps"][4]["disposition"], "blocked_pending_review")

    def test_dangerous_parameters_and_invalid_preflight_cannot_create_a_plan(self):
        data = preset()
        data["steps"][0], data["steps"][1] = data["steps"][1], data["steps"][0]
        with self.assertRaises(PolicyBlocked):
            build_plan(data)
        data = preset()
        data["steps"][6]["params"]["never_tap"] = []
        with self.assertRaises(PolicyBlocked):
            build_plan(data)
        data = preset()
        data["steps"][3]["risk"] = "read_only"
        with self.assertRaises(PolicyBlocked):
            build_plan(data)

    def test_capture_draft_plan_matches_reviewed_actions_not_actual_changes(self):
        source = json.loads((ROOT / "tests" / "fixtures" / "capture" / "synthetic.json").read_text())
        draft, _ = ingest_capture(source)
        plan = build_plan(draft)
        self.assertEqual(plan["summary"]["steps"], 17)
        self.assertEqual(plan["summary"]["proposed_mutations"], 5)
        self.assertEqual(plan["summary"]["executed"], 0)
        self.assertGreater(plan["summary"]["manual_handoffs"], 0)
        self.assertEqual(plan["summary"]["blocked_pending_review"], 0)
        self.assertIn("No device actions performed", render_plan(plan))

    def test_diff_is_deterministic_ordered_and_conservative_on_removed_gates(self):
        original = preset()
        self.assertEqual(diff_manifests(original, copy.deepcopy(original))["summary"]["total"], 0)
        changed = copy.deepcopy(original)
        changed["steps"][5], changed["steps"][4] = changed["steps"][4], changed["steps"][5]
        changed["steps"][4]["requires_confirmation"] = True
        changed["parameters"]["newly_downloaded_apps_destination"]["default"] = "Add to Home Screen"
        diff = diff_manifests(original, changed)
        self.assertGreater(diff["summary"]["safety_affecting"], 0)
        self.assertEqual(canonical_json(diff), canonical_json(diff_manifests(original, changed)))
        self.assertIn("steps", diff["source_sections_changed"])
        self.assertIn("not permission", render_diff(diff))
        changed = copy.deepcopy(original)
        changed["title"] = "SYNTHETIC REVIEW ONLY"
        diff = diff_manifests(original, changed)
        self.assertTrue(diff["local_source_review_required"])
        self.assertNotIn("SYNTHETIC REVIEW ONLY", str(diff))
        self.assertEqual(diff["changes"][0]["field"], "local-source-review")

if __name__ == "__main__":
    unittest.main()
