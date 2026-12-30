import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "new_preset.py"
VALIDATE = ROOT / "scripts" / "validate_setup.py"


class NewPresetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.preset = self.root / "presets" / "quiet-study"

    def run_cli(self, *extra, slug="quiet-study", category="focus"):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--id", slug, "--title", "Quiet study",
             "--category", category, "--summary", "Plan a quieter study session.", *extra],
            cwd=self.root, capture_output=True, text=True,
        )

    def test_defaults_produce_valid_draft(self):
        run = self.run_cli()
        self.assertEqual(run.returncode, 0, run.stderr)
        manifest = self.preset / "setup.json"
        check = subprocess.run([sys.executable, str(VALIDATE), str(manifest)], capture_output=True, text=True)
        self.assertEqual(check.returncode, 0, check.stderr)
        data = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(data["id"], self.preset.name)
        self.assertEqual(data["ios_versions"], ["18+"])
        self.assertNotIn("author", data)
        self.assertEqual(data["safety"], {
            "allow_app_deletion": False, "default_app_cleanup": "none",
            "requires_preflight_plan": True, "stop_on_auth_prompt": True, "privacy_redacted": True,
        })
        self.assertIs(data["driver_requirements"]["ios_ax_tree_expected"], False)
        self.assertEqual([(s["phase"], s["action"], s["risk"]) for s in data["steps"]], [
            ("preflight", "verify_window", "read_only"),
            ("verify", "capture_checkpoint", "read_only"),
        ])
        readme = (self.preset / "README.md").read_text(encoding="utf-8")
        for text in (data["title"], data["summary"], "untested on device"):
            self.assertIn(text, readme)

    def test_custom_output_and_metadata(self):
        out_dir = self.root / "different" / "presets"
        run = self.run_cli("--out-dir", str(out_dir), "--author", "Sample author", "--ios-version", "19+")
        self.assertEqual(run.returncode, 0, run.stderr)
        data = json.loads((out_dir / "quiet-study" / "setup.json").read_text(encoding="utf-8"))
        self.assertEqual(data["author"], "Sample author")
        self.assertEqual(data["ios_versions"], ["19+"])
        self.assertFalse(self.preset.exists())

    def test_rejects_invalid_id_and_category_before_writing(self):
        for kwargs in ({"slug": "../escaped"}, {"slug": "Bad ID"}, {"category": "not-a-category"}):
            with self.subTest(kwargs=kwargs):
                self.assertNotEqual(self.run_cli(**kwargs).returncode, 0)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_refuses_existing_directory_and_force_preserves_other_files(self):
        self.preset.mkdir(parents=True)
        for name in ("setup.json", "README.md", "notes.txt"):
            (self.preset / name).write_text("keep me", encoding="utf-8")
        self.assertNotEqual(self.run_cli().returncode, 0)
        self.assertNotEqual(self.run_cli("--force", "--summary", "short").returncode, 0)
        for name in ("setup.json", "README.md", "notes.txt"):
            self.assertEqual((self.preset / name).read_text(encoding="utf-8"), "keep me")
        run = self.run_cli("--force")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual((self.preset / "notes.txt").read_text(encoding="utf-8"), "keep me")
        self.assertIn("Draft", (self.preset / "README.md").read_text(encoding="utf-8"))
        self.assertEqual(json.loads((self.preset / "setup.json").read_text(encoding="utf-8"))["id"], "quiet-study")

    def test_force_refuses_symlink_destination(self):
        outside = self.root / "elsewhere"
        outside.mkdir()
        self.preset.parent.mkdir()
        try:
            self.preset.symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        self.assertNotEqual(self.run_cli("--force").returncode, 0)
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
