import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "export_preset.py"


class PresetBundleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.source = self.tmp / "minimal-home"
        shutil.copytree(ROOT / "presets" / self.source.name, self.source)
        self.output = self.tmp / "bundle.zip"

    def run_cli(self, *args, success=True):
        result = subprocess.run([sys.executable, "-B", str(CLI), *map(str, args)],
                                cwd=self.tmp, capture_output=True, text=True, timeout=15)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr)
        return result

    def export(self, **kwargs):
        return self.run_cli("export", self.source, self.output, **kwargs)

    def test_deterministic_and_nested_contents(self):
        nested = self.source / "notes" / "sample.txt"
        nested.parent.mkdir()
        nested.write_bytes(b"example\n")
        self.export()
        self.run_cli("verify", self.output)
        nested.chmod(0o600)
        os.utime(nested, (1_000_000_000, 1_000_000_000))
        copied = self.tmp / "second.zip"
        self.run_cli("export", self.source, copied)
        self.assertEqual(self.output.read_bytes(), copied.read_bytes())
        with ZipFile(copied) as archive:
            expected = ["README.md", "notes/sample.txt", "setup.json"]
            self.assertEqual(archive.namelist(), ["files/" + n for n in expected]
                             + ["manifest.json"])
            for info in archive.infolist():
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(info.compress_type, ZIP_STORED)
                self.assertEqual(info.external_attr >> 16, stat.S_IFREG | 0o644)
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["preset_id"], "minimal-home")
            self.assertEqual(manifest["files"], {
                p: hashlib.sha256((self.source / p).read_bytes()).hexdigest() for p in expected})

    def test_symlinks_are_not_included_or_followed(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "example.txt").write_bytes(b"not part of preset")
        try:
            (self.source / "file-link").symlink_to(outside / "example.txt")
            (self.source / "directory-link").symlink_to(outside, target_is_directory=True)
            (self.source / "dangling").symlink_to(outside / "missing")
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        self.export()
        with ZipFile(self.output) as archive:
            self.assertEqual(set(archive.namelist()),
                             {"manifest.json", "files/README.md", "files/setup.json"})

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFOs unavailable")
    def test_fifo_exclusion_and_nonregular_setup_refusal(self):
        os.mkfifo(self.source / "pipe")
        self.export()
        with ZipFile(self.output) as archive:
            self.assertNotIn("files/pipe", archive.namelist())
        (self.source / "setup.json").unlink()
        os.mkfifo(self.source / "setup.json")
        fresh = self.tmp / "invalid.zip"
        self.run_cli("export", self.source, fresh, success=False)
        self.assertFalse(fresh.exists())

    def test_invalid_setup_and_folder_id_fail_before_publication(self):
        other = self.tmp / "other"
        self.source.rename(other)
        self.run_cli("export", other, self.output, success=False)
        self.assertFalse(self.output.exists())
        other.rename(self.source)
        setup = self.source / "setup.json"
        original = json.loads(setup.read_bytes())
        original["safety"]["allow_app_deletion"] = True
        for bad in ("{", json.dumps(original), "null"):
            with self.subTest(bad=bad[:20]):
                setup.write_text(bad, encoding="utf-8")
                self.export(success=False)
                self.assertFalse(self.output.exists())

    def test_refuses_output_inside_source_and_existing_output(self):
        nested = self.source / "bundle.zip"
        self.run_cli("export", self.source, nested, success=False)
        self.assertFalse(nested.exists())
        self.output.write_bytes(b"keep this")
        self.export(success=False)
        self.assertEqual(self.output.read_bytes(), b"keep this")

    def test_verifier_rejects_changed_missing_extra_and_invalid_manifest(self):
        self.export()
        with ZipFile(self.output) as archive:
            original = {info.filename: archive.read(info) for info in archive.infolist()}
        for label, updates, removes in [
            ("changed", {"files/README.md": b"changed"}, []),
            ("missing", {}, ["files/README.md"]),
            ("extra", {"files/extra": b"extra"}, []),
            ("no manifest", {}, ["manifest.json"]),
            ("no setup", {}, ["files/setup.json"]),
            ("invalid manifest", {"manifest.json": b"not json"}, []),
            ("bad format", {"manifest.json": b'{"format":2}'}, []),
            ("unsafe path", {"files/../outside": b"not extracted"}, []),
        ]:
            with self.subTest(label=label):
                entries = {**original, **updates}
                for name in removes:
                    del entries[name]
                self.write_bundle(entries)
                self.run_cli("verify", self.output, success=False)
        # A matching digest is not enough: the archived preset itself must validate.
        manifest = json.loads(original["manifest.json"])
        original["files/setup.json"] = b"{}"
        manifest["files"]["setup.json"] = hashlib.sha256(b"{}").hexdigest()
        original["manifest.json"] = json.dumps(manifest).encode()
        self.write_bundle(original)
        self.run_cli("verify", self.output, success=False)

    def write_bundle(self, entries):
        with ZipFile(self.output, "w") as archive:
            for name, data in entries.items():
                info = ZipInfo(name)
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                archive.writestr(info, data)

    def test_duplicate_members_and_nonregular_entries_rejected(self):
        self.export()
        with ZipFile(self.output) as archive:
            readme = archive.read("files/README.md")
        with ZipFile(self.output, "a") as archive, warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Duplicate name:")
            info = ZipInfo("files/README.md")
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, readme)
        self.assertIn("duplicate member", self.run_cli(
            "verify", self.output, success=False).stderr)
        self.output.unlink()
        self.export()
        with ZipFile(self.output, "a") as archive:
            info = ZipInfo("files/link")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, b"README.md")
        self.assertIn("not a stored regular file", self.run_cli(
            "verify", self.output, success=False).stderr)

    def test_symlink_to_setup_cannot_validate_a_bundle(self):
        setup = self.source / "setup.json"
        elsewhere = self.tmp / "setup.json"
        setup.rename(elsewhere)
        try:
            setup.symlink_to(elsewhere)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        self.export(success=False)
        self.assertFalse(self.output.exists())

    def test_nonzip_rejected(self):
        self.output.write_bytes(b"not a ZIP")
        self.run_cli("verify", self.output, success=False)


if __name__ == "__main__":
    unittest.main()
