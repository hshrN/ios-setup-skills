"""Offline tests of the batch audit through its CLI, from outside the checkout."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "audit_presets.py"
DETAIL = ROOT / "scripts" / "report_preset_diff.py"
PRESETS = ROOT / "presets"
CALM = PRESETS / "calm-notifications" / "setup.json"


class BatchAuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.sample = json.loads(CALM.read_text(encoding="utf-8"))

    def write(self, root, preset_id, data=None):
        data = copy.deepcopy(self.sample if data is None else data)
        data["id"] = preset_id
        path = root / preset_id / "setup.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def cli(self, *args, status=0):
        run = subprocess.run([sys.executable, "-B", str(CLI), *map(str, args)], cwd=self.tmp,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, status, run.stderr)
        if status:
            self.assertEqual(run.stdout, "")
            self.assertNotIn("Traceback", run.stderr)
            return run.stderr
        self.assertEqual(run.stderr, "")
        return run.stdout

    def test_unique_pair_discovery_and_byte_determinism(self):
        # Four manifests must produce six pairs, regardless of creation order.
        ids = ["alpha", "bravo", "charlie", "delta"]
        first, second = self.tmp / "first", self.tmp / "second"
        for root, order in ((first, reversed(ids)), (second, ids)):
            for key in order:
                self.write(root, key)
            self.write(root / "examples", "nested")  # Not an immediate */setup.json.
        for fmt in ("json", "markdown"):
            with self.subTest(fmt=fmt):
                def output(root):
                    return self.cli("--presets-dir", root, "--format", fmt)
                self.assertEqual(output(first), output(second))
                self.assertEqual(output(first), output(first))
        data = json.loads(self.cli("--presets-dir", first))
        self.assertEqual(data["preset_ids"], ids)
        self.assertEqual(data["pair_count"], 6)
        self.assertEqual([(p["before"], p["after"]) for p in data["pairs"]],
                         list(combinations(ids, 2)))

    def test_bundled_defaults_from_another_cwd(self):
        data = json.loads(self.cli())
        ids = sorted(p.parent.name for p in PRESETS.glob("*/setup.json"))
        self.assertEqual(data["preset_ids"], ids)
        self.assertEqual(data["pair_count"], len(ids) * (len(ids) - 1) // 2)
        for p in data["pairs"]:
            counts = p["counts"]
            self.assertEqual(counts["changes"], sum(counts[k] for k in ("manual_review", "standard", "safety")))
            after = json.loads((PRESETS / p["after"] / "setup.json").read_text(encoding="utf-8"))
            self.assertEqual(counts["candidate_confirmations"], sum(s["requires_confirmation"] for s in after["steps"]))
        for k, total in data["totals"].items():
            self.assertEqual(total, sum(p["counts"][k] for p in data["pairs"]))

    def test_safety_manual_review_and_candidate_only_confirmation_counts(self):
        a = self.write(self.tmp, "alpha")
        candidate = copy.deepcopy(self.sample)
        candidate["summary"] = "A changed descriptive summary."
        step = candidate["steps"][0]
        step["requires_confirmation"] = True
        step["params"]["new-setting"] = "not-for-output"
        b = self.write(self.tmp, "bravo", candidate)
        snapshot = (a.read_bytes(), b.read_bytes())
        data = json.loads(self.cli("--presets-dir", self.tmp))
        # id + summary are standard; the gate is safety; opaque step.params needs review.
        gates = sum(s["requires_confirmation"] for s in candidate["steps"])
        counts = dict(changes=4, safety=1, standard=2, manual_review=1, candidate_confirmations=gates)
        self.assertEqual(data["pairs"], [{"before": "alpha", "after": "bravo", "counts": counts}])
        self.assertEqual(data["totals"], counts)
        md = self.cli("--presets-dir", self.tmp, "--format", "markdown")
        self.assertIn(f"| alpha | bravo | 4 | 1 | 2 | 1 | {gates} |", md)
        self.assertIn(f"| **Total** | | 4 | 1 | 2 | 1 | {gates} |", md)
        self.assertIn("no approval", md)
        self.assertNotIn("# Preset change report", md)
        detailed = self.cli("--presets-dir", self.tmp, "--format", "markdown", "--details")
        report = subprocess.check_output([sys.executable, "-B", str(DETAIL), str(a), str(b)],
                                         text=True, cwd=self.tmp)
        self.assertTrue(detailed.startswith(md))
        self.assertTrue(detailed.endswith(report))
        self.assertNotIn("not-for-output", detailed)
        self.assertEqual((a.read_bytes(), b.read_bytes()), snapshot)

    def test_empty_and_singleton_are_distinct(self):
        self.assertIn("no */setup.json", self.cli("--presets-dir", self.tmp, status=1))
        self.write(self.tmp, "only")
        data = json.loads(self.cli("--presets-dir", self.tmp))
        self.assertEqual(data["preset_ids"], ["only"])
        self.assertEqual(data["pair_count"], 0)
        self.assertEqual(data["pairs"], [])
        self.assertTrue(all(v == 0 for v in data["totals"].values()))

    def test_bad_last_manifest_aborts_without_partial_results(self):
        self.write(self.tmp, "alpha")
        self.write(self.tmp, "bravo")
        broken = self.write(self.tmp, "zulu")
        for payload in ("{", "[]", json.dumps(dict(self.sample, id="zulu", category=[]))):
            broken.write_text(payload, encoding="utf-8")
            for fmt in ("json", "markdown"):
                self.assertIn(str(broken), self.cli("--presets-dir", self.tmp, "--format", fmt, status=1))
            self.assertEqual(broken.read_text(encoding="utf-8"), payload)

    def test_invalid_root_and_cli_flags(self):
        for root in (self.tmp / "missing", CALM):
            self.assertIn("not a presets directory", self.cli("--presets-dir", root, status=1))
        self.assertIn("invalid choice", self.cli("--format", "xml", status=2))
        self.assertIn("requires --format markdown", self.cli("--details", status=2))


if __name__ == "__main__":
    unittest.main()
