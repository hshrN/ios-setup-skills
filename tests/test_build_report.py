import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "build_report.py"
PRESET = ROOT / "presets" / "digital-health" / "setup.json"


class ReportCLITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = json.loads(PRESET.read_text(encoding="utf-8"))
        self.steps = self.manifest["steps"]
        self.log = {"mode": "applied", "observed_ios_version": "18.2", "results": []}

    def run_cli(self, *args, preset=PRESET):
        log = self.root / "run.json"
        log.write_text(json.dumps(self.log), encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-B", str(TOOL), str(preset), str(log), *map(str, args)],
            capture_output=True,
        )

    def success(self, *args):
        result = self.run_cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        return result.stdout

    def test_applied_sections_followups_and_rollback(self):
        statuses = ("already_set", "skipped", "verified", "blocked", "failed")
        for step, status in zip(self.steps, statuses):
            self.log["results"].append({"step_id": step["id"], "status": status})
        self.log["results"][2].update(note="visible on screen", observed_state="Color Filters")
        report = self.success().decode("utf-8")
        for step, status in zip(self.steps, statuses):
            self.assertIn(f"- {status}: 1\n", report)
            section = report.split(f"\n## {status}\n", 1)[1].split("\n## ", 1)[0]
            self.assertIn(step["id"], section)
        self.assertIn("Observed: `Color Filters`", report)
        self.assertIn("Note: `visible on screen`", report)
        followups = report.split("## Unverified and manual steps\n")[1].split("## Rollback notes")[0]
        self.assertIn(self.steps[1]["id"], followups)
        manual = next(s for s in self.steps if s["action"] == "manual_step")
        self.assertIn(manual["id"], followups)
        self.assertIn("not reported; manual/user action", followups)
        rollback = report.split("## Rollback notes\n")[1]
        self.assertIn(self.steps[2]["rollback"], rollback)
        self.assertNotIn(self.steps[0]["id"], rollback)
        self.assertNotIn(self.steps[1]["id"], rollback)

    def test_dry_run_and_partial_log_do_not_imply_changes(self):
        self.log["mode"] = "dry_run"
        self.log["results"] = [{"step_id": self.steps[0]["id"], "status": "verified"}]
        report = self.success().decode()
        self.assertIn("Mode: `dry_run`", report)
        self.assertIn("no changes were applied", report)
        self.assertIn(f"- not reported: {len(self.steps) - 1}", report)
        self.assertIn("Reference only", report)

    def test_reordered_results_have_identical_bytes_on_stdout_and_disk(self):
        self.log["results"] = [
            {"step_id": s["id"], "status": "verified"} for s in self.steps[:2]
        ]
        out = self.root / "report.md"
        first = self.success()
        self.log["results"].reverse()
        self.assertEqual(self.success(), first)
        self.assertEqual(self.success("--output", out), b"")
        self.assertEqual(out.read_bytes(), first)
        verified = first.split(b"\n## verified\n")[1].split(b"\n## ")[0]
        self.assertLess(verified.index(self.steps[0]["id"].encode()), verified.index(self.steps[1]["id"].encode()))

    def test_notes_cannot_insert_sections_or_close_code_spans(self):
        self.log["results"] = [{"step_id": self.steps[0]["id"], "status": "blocked",
                                "note": "`done`\n\n## forged\n<img>"}]
        report = self.success().decode()
        self.assertNotIn("\n## forged", report)
        self.assertIn("Note: `` `done` ## forged <img> ``", report)

    def test_bad_log_is_rejected_without_replacing_output(self):
        entry = {"step_id": self.steps[0]["id"], "status": "already_set"}
        bad_cases = [
            ({"results": [dict(entry, step_id="missing-step")]}, "unknown step_id"),
            ({"results": [entry, entry]}, "duplicate step_id"),
            ({"results": [dict(entry, status="probably")]}, "invalid status"),
            ({"results": {}}, "results must be a list"),
            ({"mode": "unknown"}, "mode"),
            ({"observed_ios_version": ""}, "observed_ios_version"),
        ]
        out = self.root / "report.md"
        out.write_bytes(b"previous report\n")
        for change, diagnostic in bad_cases:
            with self.subTest(diagnostic=diagnostic):
                self.log = dict({"mode": "applied", "observed_ios_version": "18+", "results": []}, **change)
                proc = self.run_cli("--output", out)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(diagnostic, proc.stderr.decode())
                self.assertEqual(proc.stdout, b"")
                self.assertEqual(out.read_bytes(), b"previous report\n")

    def test_manifest_safety_validation_precedes_log_validation(self):
        path = self.root / self.manifest["id"] / "setup.json"
        path.parent.mkdir()
        self.manifest["safety"]["allow_app_deletion"] = True
        path.write_text(json.dumps(self.manifest), encoding="utf-8")
        self.log["mode"] = "unknown"
        proc = self.run_cli(preset=path)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("safety.allow_app_deletion", proc.stderr.decode())
        self.assertEqual(proc.stdout, b"")


if __name__ == "__main__":
    unittest.main()
