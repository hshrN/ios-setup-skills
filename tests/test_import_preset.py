"""Exercise the offline import CLI without writing to the bundled presets."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import import_preset


class ImportPresetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.source = self.work / "source" / "minimal-home"
        shutil.copytree(ROOT / "presets" / "minimal-home", self.source)
        self.root = self.work / "presets"
        self.root.mkdir()
        self.dest = self.root / self.source.name
        self.manifest = self.source / "setup.json"

    def run_cli(self, *args, source=None, root=None, ok=True):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "import_preset.py"), str(source or self.source),
             "--presets-root", str(root or self.root), *args],
            capture_output=True, text=True, timeout=10, cwd=self.work,
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(result.stderr)
            self.assertNotIn("Traceback", result.stderr)
        return result

    def test_import_copies_complete_tree_unchanged(self):
        nested = self.source / "notes" / "details.txt"
        nested.parent.mkdir()
        nested.write_bytes(b"offline notes\n")
        self.run_cli()
        self.assertEqual(list(self.root.iterdir()), [self.dest])
        for f in self.source.rglob("*"):
            if f.is_file():
                self.assertEqual((self.dest / f.relative_to(self.source)).read_bytes(), f.read_bytes())

    def test_invalid_manifests_do_not_write_even_with_force(self):
        self.run_cli()
        original = (self.dest / "setup.json").read_bytes()
        data = json.loads(original)
        for invalid in ("{", json.dumps(dict(data, category=[])),
                        json.dumps(dict(data, id="../escape")),
                        json.dumps(dict(data, safety=dict(data["safety"], allow_app_deletion=True)))):
            with self.subTest(example=invalid[:35]):
                self.manifest.write_text(invalid, encoding="utf-8")
                self.assertIn("invalid setup.json", self.run_cli("--force", ok=False).stderr)
                self.assertEqual((self.dest / "setup.json").read_bytes(), original)
                self.assertEqual(list(self.root.iterdir()), [self.dest])

    def test_force_is_required_and_replaces_instead_of_merging(self):
        self.run_cli()
        stale = self.dest / "stale.txt"
        stale.write_bytes(b"old")
        (self.source / "README.md").write_text("updated", encoding="utf-8")
        self.assertIn("--force", self.run_cli(ok=False).stderr)
        self.run_cli("--fo", ok=False)
        self.assertEqual(stale.read_bytes(), b"old")
        self.run_cli("--force")
        self.assertFalse(stale.exists())
        self.assertEqual((self.dest / "README.md").read_text(encoding="utf-8"), "updated")

    def test_bad_source_root_and_missing_manifest(self):
        self.run_cli(source=self.work / "absent", ok=False)
        self.run_cli(source=self.manifest, ok=False)
        self.run_cli(root=self.manifest, ok=False)
        self.manifest.unlink()
        self.run_cli(ok=False)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_overlapping_paths_are_rejected(self):
        self.run_cli("--force", root=self.source.parent, ok=False)
        nested = self.source / "nested"
        nested.mkdir()
        self.run_cli("--force", root=nested, ok=False)
        self.assertEqual(list(nested.iterdir()), [])
        inside_dest = self.dest / "nested" / self.source.name
        shutil.copytree(self.source, inside_dest)
        self.run_cli("--force", source=inside_dest, ok=False)
        self.assertTrue((inside_dest / "setup.json").is_file())

    def test_source_and_destination_links_are_not_followed(self):
        external = self.work / "outside"
        external.mkdir()
        sentinel = external / "keep"
        sentinel.write_bytes(b"unchanged")
        self.dest.symlink_to(external, target_is_directory=True)
        self.run_cli("--force", ok=False)
        self.dest.unlink()
        leaf = self.source / "linked"
        leaf.symlink_to(external, target_is_directory=True)
        self.run_cli(ok=False)
        self.assertEqual(sentinel.read_bytes(), b"unchanged")
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX FIFO")
    def test_special_file_fails_without_installing_partial_tree(self):
        os.mkfifo(self.source / "pipe")
        self.run_cli(ok=False)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_failed_publish_restores_previous_preset(self):
        self.run_cli()
        marker = self.dest / "existing.txt"
        marker.write_bytes(b"keep")
        rename = Path.rename

        def fail_publish(path, target):
            if path.parent.name == "incoming":
                raise OSError("simulated rename failure")
            return rename(path, target)

        with patch.object(Path, "rename", fail_publish):
            with self.assertRaisesRegex(OSError, "simulated rename failure"):
                import_preset.import_preset(self.source, self.root, force=True)
        self.assertEqual(marker.read_bytes(), b"keep")
        self.assertEqual(list(self.root.iterdir()), [self.dest])


if __name__ == "__main__":
    unittest.main()
