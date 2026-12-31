"""Offline tests of the read-only Markdown report, including its CLI entry point."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "report_preset_diff.py"
CALM = ROOT / "presets" / "calm-notifications" / "setup.json"
HEALTH = ROOT / "presets" / "digital-health" / "setup.json"

with patch.object(sys, "path", [str(CLI.parent)] + sys.path):
    import report_preset_diff as report


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.sample = json.loads(CALM.read_text(encoding="utf-8"))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)

    def run_cli(self, before, after, *, valid=True):
        result = subprocess.run([sys.executable, "-B", str(CLI), str(before), str(after)],
                                cwd=self.tmp, capture_output=True, text=True, check=False)
        if valid:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            return result.stdout
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def write(self, data, **kwargs):
        path = self.tmp / "candidate.json"
        path.write_text(json.dumps(data, **kwargs), encoding="utf-8")
        return path

    def test_no_changes_does_not_waive_existing_confirmations(self):
        output = self.run_cli(CALM, CALM)
        self.assertIn("No changes.", output)
        self.assertNotIn(report.SAFETY, output)
        self.assertIn("grants no approval", output)
        self.assertIn("enable-scheduled-summary", output)
        self.assertIn("confirm-summary-apps", output)  # read_only but explicitly flagged
        self.assertNotIn("preflight-mirror-window", output)

    def test_real_presets_show_candidate_only_gates_in_execution_order(self):
        output = self.run_cli(HEALTH, CALM)
        self.assertIn("default_app_cleanup", output)
        self.assertIn("remove-from-home-screen", output)
        self.assertIn(report.SAFETY, output)
        self.assertIn(report.STANDARD, output)
        self.assertNotIn(report.REVIEW, output)
        gates = output.split("## Required confirmations (candidate)")[1].split("## Other")[0]
        self.assertEqual([line.split("`")[1].strip() for line in gates.splitlines() if line.startswith("- ")],
                         ["enable-scheduled-summary", "confirm-summary-apps"])
        self.assertNotIn("enable-grayscale-filter", gates)  # removed, not a candidate gate
        self.assertIn("if verification fails", output)
        self.assertIn("wait for the user's choice", output)

    def test_classification_gates_and_determinism(self):
        candidate = copy.deepcopy(self.sample)
        candidate["safety"]["default_app_cleanup"] = "keep-in-folders"
        candidate["steps"][0].update(requires_confirmation=True, title="Inspect window")
        candidate["parameters"]["show_previews_mode"]["default"] = "Always"
        candidate["parameters"]["unused"] = {"type": "integer", "description": "Unused knob", "default": 9}
        candidate["steps"].reverse()
        path = self.write(candidate)
        snapshots = (CALM.read_bytes(), path.read_bytes())
        output = self.run_cli(CALM, path)
        self.assertEqual((CALM.read_bytes(), path.read_bytes()), snapshots)
        self.assertEqual(list(self.tmp.iterdir()), [path])
        safety, rest = output.split("## Safety-affecting changes")[1].split("## Standard changes")
        self.assertIn("default_app_cleanup", safety)
        self.assertIn("requires_confirmation", safety)
        self.assertIn("show_previews_mode", safety)
        self.assertIn("Reordered", safety)
        standard, gates = rest.split("## Required confirmations")
        self.assertIn("unused", standard)
        self.assertIn("title", standard)
        self.assertIn("preflight-mirror-window", gates)
        self.assertEqual(output, self.run_cli(CALM, self.write(candidate, indent=4, sort_keys=True)))

    def test_removed_flags_do_not_turn_manual_interaction_into_approval(self):
        for step in self.sample["steps"]:
            step["requires_confirmation"] = False
            step["risk"] = "read_only"
        path = self.write(self.sample)
        output = self.run_cli(path, path)
        self.assertIn("No candidate step sets requires_confirmation to true", output)
        self.assertIn("wait for the user's choice or action (ask_user)", output)
        self.assertIn("grants no approval", output)

    def test_arbitrary_payload_requires_review_without_leaking_value_or_injecting_markdown(self):
        key = "option`name\n## Approved"
        self.sample["steps"][0]["params"][key] = "DO-NOT-PRINT-PAYLOAD"
        output = self.run_cli(CALM, self.write(self.sample))
        self.assertIn("## Manual review required (1)", output)
        self.assertIn("impact is unknown", output)
        self.assertIn("`` option`name\\n## Approved ``", output)
        self.assertNotIn("\n## Approved", output)
        self.assertNotIn("DO-NOT-PRINT-PAYLOAD", output)

    def test_unknown_comparison_path_operation_and_malformed_records(self):
        records = [
            {"op": "replace", "before": "a", "after": "b", "path": ["future"]},
            {"op": "add", "after": True, "path": ["safety", "unrecognized_flag"]},
            {"op": "guess", "after": "approved", "path": ["title"]},
            {"op": "replace", "path": ["title"]},
            {"op": "order", "before": [], "after": "x", "path": ["steps"]},
            None,
        ]
        output = report.render(self.sample, self.sample, records)
        self.assertIn("## Manual review required (6)", output)
        self.assertNotIn(report.STANDARD, output)
        self.assertNotIn(report.SAFETY, output)

    def test_invalid_or_missing_inputs_produce_no_report(self):
        path = self.write(self.sample)
        missing = self.tmp / "missing"
        for pair in ((missing, CALM), (CALM, missing)):
            self.assertIn("No such file", self.run_cli(*pair, valid=False))
        path.write_text("{", encoding="utf-8")
        self.run_cli(path, CALM, valid=False)
        for field, value in (("action", []), ("risk", "destructive"), ("requires_confirmation", False)):
            with self.subTest(field=field):
                data = copy.deepcopy(self.sample)
                step = next(s for s in data["steps"] if s["risk"] == "requires_confirmation")
                step[field] = value
                path = self.write(data)
                snapshot = path.read_bytes()
                self.run_cli(CALM, path, valid=False)
                self.assertEqual(path.read_bytes(), snapshot)


if __name__ == "__main__":
    unittest.main()
