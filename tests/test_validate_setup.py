from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import validate_setup  # noqa: E402


class BundledPresetCoverageTests(unittest.TestCase):
    maxDiff = None

    def test_bundled_preset_coverage_matrix(self) -> None:
        fixture = ROOT / "tests" / "fixtures" / "preset_coverage" / "expected_presets.json"
        expected = json.loads(fixture.read_text(encoding="utf-8"))
        manifests = {path.parent.name: path for path in (ROOT / "presets").glob("*/setup.json")}
        self.assertSetEqual(set(manifests), set(expected), "bundled preset folders")

        for slug, path in sorted(manifests.items()):
            preset = json.loads(path.read_text(encoding="utf-8"))
            observed = {
                "id": preset["id"],
                "category": preset["category"],
                "safety.default_app_cleanup": preset["safety"]["default_app_cleanup"],
                "step_phases": [step["phase"] for step in preset["steps"]],
                "parameter_keys": sorted(preset["parameters"]),
            }
            with self.subTest(preset=slug):
                self.assertDictEqual(observed, expected[slug])


class ValidateSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sample_path = ROOT / "presets" / "minimal-home" / "setup.json"
        self.sample = json.loads(self.sample_path.read_text(encoding="utf-8"))

    def test_all_bundled_presets_are_valid(self) -> None:
        preset_files = sorted((ROOT / "presets").glob("*/setup.json"))
        self.assertGreaterEqual(len(preset_files), 3)
        for path in preset_files:
            with self.subTest(preset=path.parent.name):
                ok, errors = validate_setup.validate_file(path)
                self.assertTrue(ok, msg=f"{path}: {errors}")

    def test_rejects_app_deletion_enabled(self) -> None:
        bad = copy.deepcopy(self.sample)
        bad["safety"]["allow_app_deletion"] = True
        errors = validate_setup.validate_manifest(bad)
        self.assertTrue(any("allow_app_deletion" in e for e in errors))

    def test_rejects_forbidden_navigation_targets(self) -> None:
        bad = copy.deepcopy(self.sample)
        bad["steps"][2]["target"]["navigation_path"] = ["Settings", "Face ID & Passcode"]
        errors = validate_setup.validate_manifest(bad)
        self.assertTrue(any("forbidden term" in e for e in errors))

    def test_rejects_missing_confirmation_flag_for_risky_step(self) -> None:
        bad = copy.deepcopy(self.sample)
        risky = next(s for s in bad["steps"] if s["risk"] == "requires_confirmation")
        risky["requires_confirmation"] = False
        errors = validate_setup.validate_manifest(bad)
        self.assertTrue(any("requires_confirmation to true" in e for e in errors))

    def test_rejects_destructive_step_risk(self) -> None:
        bad = copy.deepcopy(self.sample)
        bad["steps"][3]["risk"] = "destructive"
        bad["steps"][3]["requires_confirmation"] = True
        errors = validate_setup.validate_manifest(bad)
        self.assertTrue(any("destructive" in e for e in errors))

    def test_rejects_missing_driver_capability(self) -> None:
        bad = copy.deepcopy(self.sample)
        bad["driver_requirements"]["capabilities"].remove("pointer_long_press")
        errors = validate_setup.validate_manifest(bad)
        self.assertTrue(any("pointer_long_press" in e for e in errors))

    def test_rejects_unknown_parameter_ref(self) -> None:
        bad = copy.deepcopy(self.sample)
        bad["steps"][3]["parameter_ref"] = "does_not_exist"
        errors = validate_setup.validate_manifest(bad)
        self.assertTrue(any("parameter_ref" in e for e in errors))

    def test_rejects_folder_id_mismatch(self) -> None:
        bad = copy.deepcopy(self.sample)
        bad["id"] = "wrong-slug"
        errors = validate_setup.validate_manifest(bad, source_path=self.sample_path)
        self.assertTrue(any("does not match manifest id" in e for e in errors))

    def test_rejects_ios_ax_tree_expectation(self) -> None:
        bad = copy.deepcopy(self.sample)
        bad["driver_requirements"]["ios_ax_tree_expected"] = True
        errors = validate_setup.validate_manifest(bad)
        self.assertTrue(any("ios_ax_tree_expected" in e for e in errors))

    def test_rejects_missing_preflight(self) -> None:
        bad = copy.deepcopy(self.sample)
        bad["steps"] = [s for s in bad["steps"] if s["phase"] != "preflight"]
        errors = validate_setup.validate_manifest(bad)
        self.assertTrue(any("preflight" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
