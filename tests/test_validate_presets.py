"""End-to-end contracts for the offline JSON batch validator."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "validate_presets.py"
BUNDLED = ROOT / "presets"
SAMPLE = BUNDLED / "digital-health" / "setup.json"


class BatchValidationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def cli(self, *args, code=0):
        p = subprocess.run([sys.executable, "-B", str(CLI), *map(str, args)],
                           cwd=self.directory, capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr + p.stdout)
        return p

    def test_bundled_defaults_are_location_independent(self):
        document = self.cli().stdout
        self.assertEqual(document, self.cli("--presets-dir", BUNDLED).stdout)
        report = json.loads(document)
        names = sorted(p.relative_to(BUNDLED).as_posix() for p in BUNDLED.glob("*/setup.json"))
        self.assertTrue(names)
        self.assertEqual(report["totals"], {"total": len(names), "valid": len(names), "invalid": 0})
        self.assertEqual(report["results"], [{"path": n, "status": "valid", "errors": []}
                                             for n in names])
        self.assertEqual(report["errors"], [])

    def test_mixed_inputs_errors_exit_and_order(self):
        good = Path("valid.json")
        bad = Path("bad.json")
        malformed = Path("malformed.json")
        missing = Path("missing.json")
        (self.directory / good).write_bytes(SAMPLE.read_bytes())
        (self.directory / bad).write_text("null", encoding="utf-8")
        (self.directory / malformed).write_text("{", encoding="utf-8")
        paths = [good, bad, malformed, missing]
        before = {p: (self.directory / p).read_bytes() for p in paths if (self.directory / p).exists()}
        document = self.cli(*paths, code=1).stdout
        self.assertEqual(document, self.cli(*reversed(paths), good, code=1).stdout)
        report = json.loads(document)
        self.assertEqual(report["totals"], {"total": 4, "valid": 1, "invalid": 3})
        rows = report["results"]
        self.assertEqual([r["path"] for r in rows], sorted(map(str, paths)))
        self.assertEqual([r["status"] for r in rows], ["invalid", "invalid", "invalid", "valid"])
        self.assertEqual(rows[0]["errors"], ["Manifest root must be a JSON object"])
        self.assertIn("Failed to parse JSON", rows[1]["errors"][0])
        self.assertTrue(rows[2]["errors"])
        self.assertEqual(before, {p: (self.directory / p).read_bytes() for p in before})
        self.assertFalse((self.directory / missing).exists())

    def test_unhashable_enum_reports_error_and_continues(self):
        data = json.loads(SAMPLE.read_bytes())
        data["category"] = {}
        (self.directory / "bad.json").write_text(json.dumps(data), encoding="utf-8")
        report = json.loads(self.cli("bad.json", SAMPLE, code=1).stdout)
        self.assertEqual(report["totals"], {"total": 2, "valid": 1, "invalid": 1})
        row = next(row for row in report["results"] if row["path"] == "bad.json")
        self.assertEqual(row["status"], "invalid")
        self.assertTrue(row["errors"])

    def test_empty_and_missing_roots_return_structured_failure(self):
        for root in (self.directory, self.directory / "not-there"):
            with self.subTest(root=root):
                report = json.loads(self.cli("--presets-dir", root, code=1).stdout)
                self.assertEqual(report["results"], [])
                self.assertEqual(report["totals"], {"total": 0, "valid": 0, "invalid": 0})
                self.assertTrue(report["errors"])

    def test_saved_reports_match_stdout_including_failure(self):
        for name, args, rc in (("good", [SAMPLE], 0), ("missing", ["unknown.json"], 1),
                               ("empty", ["--presets-dir", "."], 1)):
            out = self.directory / (name + "-report.json")
            result = self.cli(*args, "--output", out, code=rc)
            self.assertEqual(out.read_bytes(), result.stdout.encode("utf-8"))
            self.assertIn("totals", json.loads(result.stdout))

    def test_output_refuses_to_clobber(self):
        source = self.directory / "input.json"
        source.write_bytes(SAMPLE.read_bytes())
        saved = self.directory / "saved.json"
        saved.write_bytes(b"keep")
        for target in [source, saved]:
            result = self.cli(source, "--output", target, code=1)
            self.assertIn("Cannot write report", result.stderr)
        self.assertEqual(source.read_bytes(), SAMPLE.read_bytes())
        self.assertEqual(saved.read_bytes(), b"keep")
        self.cli("missing", "--output", "missing", code=1)
        self.assertFalse((self.directory / "missing").exists())


if __name__ == "__main__":
    unittest.main()
