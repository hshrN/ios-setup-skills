import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from studio_manifest import (
    StudioError, apply_defaults, atomic_output, canonical_json, discover,
    load_manifest, new_preset, read_json_bytes, read_regular, require_manifest,
    schema_document, schema_errors, validate,
)
from studio_compare import audit, classify, compare, confirmations, render_diff
from studio_bundle import load_bundle

TOOL = ROOT / "scripts" / "preset_studio.py"


class StudioManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest, self.path = load_manifest("digital-health")

    def test_all_bundled_presets_use_actual_schema_and_safety_validator(self):
        schema = schema_document()
        paths = discover()
        self.assertEqual(len(paths), 3)
        for path in paths:
            data, resolved = load_manifest(path, schema=schema)
            self.assertEqual(path, resolved)
            self.assertEqual(validate(data, expected_id=path.parent.name, schema=schema), [])

    def test_strict_json_duplicate_keys_nonfinite_and_invalid_unicode(self):
        for invalid in (
            b'{"a":1,"a":2}', b'{"a":{"b":1,"b":2}}', b'{"a":NaN}', b'{"a":1e9999}',
            b'{"a":"\\ud800"}', b'{"a":"\xff"}', b'{"a":', b'[' * 80 + b'0' + b']' * 80,
        ):
            with self.subTest(invalid=invalid[:40]):
                with self.assertRaises(StudioError):
                    read_json_bytes(invalid)

    def test_schema_supports_the_pinned_subset_and_refuses_external_refs(self):
        schema = schema_document()
        self.assertEqual(schema_errors(self.manifest, schema), [])
        with self.assertRaises(StudioError):
            schema_errors({}, {"$ref": "https://example.invalid/schema"})
        with self.assertRaises(StudioError):
            schema_errors({}, {"dependentSchemas": {}})
        with self.assertRaises(StudioError):
            schema_errors({}, {"$ref": "#/$defs/cycle", "$defs": {"cycle": {"$ref": "#/$defs/cycle"}}})
        changed = copy.deepcopy(self.manifest)
        changed["safety"]["allow_app_deletion"] = 0
        self.assertTrue(schema_errors(changed, schema))
        self.assertTrue(validate(changed))

    def test_manifest_safety_and_type_guards_remain_authoritative(self):
        cases = []
        changed = copy.deepcopy(self.manifest)
        changed["safety"]["stop_on_auth_prompt"] = False
        cases.append(changed)
        changed = copy.deepcopy(self.manifest)
        changed["steps"][2]["risk"] = "destructive"
        cases.append(changed)
        changed = copy.deepcopy(self.manifest)
        changed["steps"][2]["requires_confirmation"] = False
        cases.append(changed)
        changed = copy.deepcopy(self.manifest)
        changed["steps"][0]["target"]["navigation_path"] = ["Settings", "Face ID"]
        cases.append(changed)
        changed = copy.deepcopy(self.manifest)
        changed["id"] += "\n"
        cases.append(changed)
        changed = copy.deepcopy(self.manifest)
        changed["parameters"]["enable_grayscale"]["default"] = 1
        cases.append(changed)
        for data in cases:
            with self.assertRaises(StudioError):
                require_manifest(data)

    def test_typed_draft_overrides_leave_input_and_gates_unchanged(self):
        original = canonical_json(self.manifest)
        edited = apply_defaults(self.manifest, ['enable_grayscale=false', 'distracting_categories=["sample"]'])
        self.assertIs(edited["parameters"]["enable_grayscale"]["default"], False)
        self.assertEqual(edited["parameters"]["distracting_categories"]["default"], ["sample"])
        self.assertEqual(confirmations(edited), confirmations(self.manifest))
        self.assertEqual(canonical_json(self.manifest), original)
        for overrides in (
            ["enable_grayscale=1"], ["unknown=true"], ["enable_grayscale=false", "enable_grayscale=true"],
            ["enable_grayscale"], ['distracting_categories=["valid",1]'],
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaises(StudioError):
                    apply_defaults(self.manifest, overrides)

    def test_new_preset_only_has_reviewed_preflight(self):
        draft = new_preset("sample-draft", "Sample Draft", "A synthetic review-only starter.")
        self.assertEqual(validate(draft), [])
        self.assertEqual(len(draft["steps"]), 1)
        self.assertEqual(draft["steps"][0]["risk"], "read_only")
        self.assertTrue(draft["safety"]["requires_preflight_plan"])

    def test_regular_reader_and_atomic_output_refuse_symlinks_without_following(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            original = root / "source.json"
            original.write_bytes(b"source")
            target = root / "target"
            try:
                target.symlink_to(original)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation unsupported")
            with self.assertRaises(StudioError):
                read_regular(target)
            with self.assertRaises(StudioError):
                atomic_output(target, b"changed", force=True)
            with self.assertRaises(StudioError):
                atomic_output(original, b"changed", inputs=[original], force=True)
            self.assertEqual(original.read_bytes(), b"source")
            if hasattr(os, "mkfifo"):
                fifo = root / "fifo"
                os.mkfifo(fifo)
                with self.assertRaises(StudioError):
                    read_regular(fifo)


class StudioCompareTests(unittest.TestCase):
    def setUp(self):
        self.left, _ = load_manifest("digital-health")

    def test_identical_diff_and_gate_counts(self):
        report = compare(self.left, copy.deepcopy(self.left))
        self.assertEqual(report["summary"]["total"], 0)
        self.assertEqual(report["before_confirmations"], report["after_confirmations"])
        self.assertEqual(len(report["after_confirmations"]), 4)
        self.assertEqual(report["execution"], "review_only_no_changes_applied")

    def test_diff_aligns_ids_and_classifies_parameter_safety_and_order(self):
        right = apply_defaults(self.left, ["enable_grayscale=false"])
        right["title"] = "Changed Title"
        right["steps"][1], right["steps"][2] = right["steps"][2], right["steps"][1]
        right["steps"][0]["notes"] = "Reviewed wording"
        report = compare(self.left, right)
        changes = {change["path"]: change for change in report["changes"]}
        parameter = changes["/parameters/enable_grayscale/default"]
        self.assertEqual(parameter["classification"], "safety-affecting")
        self.assertEqual(parameter["affected_confirmation_ids"], ["enable-grayscale-filter"])
        self.assertEqual(changes["/title"]["classification"], "standard")
        self.assertEqual(changes["/steps/@order"]["classification"], "safety-affecting")
        self.assertEqual(changes["/steps/preflight-mirror-window/notes"]["classification"], "standard")
        self.assertTrue(all("/steps/1/" not in key for key in changes))
        self.assertEqual(report, compare(self.left, right))
        self.assertIn("Target confirmation gates", render_diff(report))

    def test_removed_confirmation_is_not_treated_as_clearance(self):
        right = copy.deepcopy(self.left)
        right["steps"] = [step for step in right["steps"] if step["id"] != "enable-grayscale-filter"]
        report = compare(self.left, right)
        change = next(item for item in report["changes"] if item["path"] == "/steps/enable-grayscale-filter")
        self.assertEqual(change["change"], "remove")
        self.assertEqual(change["classification"], "safety-affecting")
        self.assertIn("enable-grayscale-filter", change["affected_confirmation_ids"])
        self.assertIn("enable-grayscale-filter", {item["step_id"] for item in report["before_confirmations"]})
        self.assertNotIn("enable-grayscale-filter", {item["step_id"] for item in report["after_confirmations"]})
        classified = classify({"path": "/unclassified/value", "change": "add", "after": 1}, self.left, right)
        self.assertEqual(classified["classification"], "manual-review")

    def test_pairwise_audit_deterministic_and_totals_match_pairs(self):
        records = [load_manifest(path)[0] for path in discover()]
        result = audit(records)
        self.assertEqual(result, audit(list(reversed(records))))
        self.assertEqual(result["summary"]["pair_count"], 3)
        for field in ("total", "standard", "safety_affecting", "manual_review"):
            self.assertEqual(result["summary"][field], sum(pair["summary"][field] for pair in result["pairs"]))
        self.assertEqual(audit(records[:1])["summary"]["pair_count"], 0)

    def test_markdown_escapes_injected_markup_and_backticks(self):
        right = copy.deepcopy(self.left)
        right["summary"] = "Review <script>alert(\u0060x\u0060)</script> safely."
        report = render_diff(compare(self.left, right))
        self.assertNotIn("<script>", report)
        self.assertIn(r"\u003cscript\u003e", report)


class StudioCLIIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = ROOT / "presets" / "digital-health" / "setup.json"
        self.source_bytes = self.source.read_bytes()

    def run_cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, "-B", str(TOOL), *map(str, args)],
                                cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr.decode("utf-8"))
        return result

    def test_create_edit_fork_revise_and_validation_are_end_to_end(self):
        draft = self.root / "new-sample"
        self.run_cli("create", "new-sample", "--title", "Sample draft", "--summary", "A synthetic local draft.", "--output-dir", draft)
        self.assertTrue((draft / "README.md").is_file())
        self.assertEqual(load_manifest(draft)[0]["id"], "new-sample")

        fork = self.root / "sample-fork"
        self.run_cli("fork", self.source, "sample-fork", "--set", "enable_grayscale=false", "--output-dir", fork)
        self.assertIs(load_manifest(fork)[0]["parameters"]["enable_grayscale"]["default"], False)
        edit = self.root / "digital-health"
        self.run_cli("edit", self.source, "--title", "Local review", "--output-dir", edit)
        self.assertEqual(load_manifest(edit)[0]["title"], "Local review")
        self.assertEqual(self.source.read_bytes(), self.source_bytes)

        next_folder = self.root / "next"
        next_folder.mkdir()
        patch = self.root / "patch.json"
        patch.write_bytes(canonical_json({"summary": "A revised synthetic description."}))
        self.run_cli("revise", self.source, "--patch", patch, "--output-dir", next_folder / "digital-health")
        self.assertTrue(load_manifest(next_folder / "digital-health")[0]["summary"].startswith("A revised"))
        report = json.loads(self.run_cli("validate", draft, fork, edit).stdout)
        self.assertEqual(report["summary"], {"total": 3, "valid": 3, "invalid": 0})

    def test_invalid_authoring_and_conflicting_output_do_not_write(self):
        bad = self.root / "bad"
        self.run_cli("fork", self.source, "bad", "--set", "enable_grayscale=1", "--output-dir", bad, ok=False)
        self.assertFalse(bad.exists())
        patch = self.root / "bad.json"
        patch.write_bytes(canonical_json({"safety": {}}))
        self.run_cli("revise", self.source, "--patch", patch, "--output-dir", self.root / "digital-health", ok=False)
        self.assertFalse((self.root / "digital-health").exists())
        self.run_cli("edit", self.source, "--output-dir", self.source.parent, ok=False)
        self.assertEqual(self.source.read_bytes(), self.source_bytes)

    def test_validation_reports_missing_invalid_and_empty_batches(self):
        invalid = self.root / "invalid.json"
        invalid.write_text("{broken")
        missing = self.root / "missing.json"
        report = json.loads(self.run_cli("validate", self.source, invalid, missing, ok=False).stdout)
        self.assertEqual(report["summary"], {"total": 3, "valid": 1, "invalid": 2})
        empty = self.root / "empty"
        empty.mkdir()
        result = json.loads(self.run_cli("--presets-dir", empty, "validate", ok=False).stdout)
        self.assertEqual(result["summary"]["total"], 0)
        self.assertFalse(result["valid"])

    def test_review_pipeline_is_deterministic_and_artifact_hashes_are_exact(self):
        first = self.root / "review-one"
        second = self.root / "review-two"
        self.run_cli("review", "--output-dir", first)
        self.run_cli("review", "--output-dir", second)
        expected = {"validation.json", "audit.json", "audit.md", "presets.zip", "preview.html", "review.json"}
        self.assertEqual({path.name for path in first.iterdir()}, expected)
        for name in expected:
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes(), name)
        receipt = json.loads((first / "review.json").read_bytes())
        for artifact in receipt["artifacts"]:
            data = (first / artifact["name"]).read_bytes()
            self.assertEqual(artifact["bytes"], len(data))
            self.assertEqual(artifact["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(len(load_bundle(first / "presets.zip")[1]), 3)
        self.assertEqual(self.source.read_bytes(), self.source_bytes)
        self.run_cli("review", "--output-dir", first, ok=False)

    def test_artifacts_cannot_overwrite_source_or_existing_file_without_flag(self):
        report = self.root / "report.json"
        report.write_text("original")
        self.run_cli("list", "--output", report, ok=False)
        self.assertEqual(report.read_text(), "original")
        self.run_cli("list", "--output", report, "--force")
        self.assertEqual(len(json.loads(report.read_bytes())["presets"]), 3)
        self.run_cli("diff", self.source, self.source, "--output", self.source, "--force", ok=False)
        self.assertEqual(self.source.read_bytes(), self.source_bytes)

    def test_failed_review_writes_no_directory(self):
        bad = self.root / "bad.json"
        bad.write_text("{}")
        output = self.root / "failed"
        self.run_cli("review", self.source, bad, "--output-dir", output, ok=False)
        self.assertFalse(output.exists())
