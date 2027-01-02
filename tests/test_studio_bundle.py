import copy
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from studio_bundle import (
    INDEX_NAME, MAX_MANIFEST_BYTES, build_bundle, bundle_summary, file_record,
    import_bundle, import_plan, load_bundle, verify_bytes, zip_bytes,
)
from studio_manifest import StudioError, canonical_json, digest, load_manifest, load_many


class StudioBundleTests(unittest.TestCase):
    def setUp(self):
        self.rows = load_many([])
        self.archive = build_bundle(self.rows)
        self.verified = verify_bytes(self.archive)
        self.index, self.manifests, self.members = self.verified

    def repack(self, members):
        return zip_bytes(members)

    def test_deterministic_zip_hashes_modes_and_optional_readmes(self):
        first = build_bundle(self.rows)
        second = build_bundle(list(reversed(self.rows)))
        self.assertEqual(first, second)
        with zipfile.ZipFile(io.BytesIO(first)) as archive:
            names = archive.namelist()
            self.assertEqual(names, sorted(names))
            self.assertEqual(len(names), 4)
            for info in archive.infolist():
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
                self.assertEqual(info.external_attr >> 16, stat.S_IFREG | 0o644)
        with_readmes = verify_bytes(build_bundle(self.rows, include_readme=True))
        self.assertEqual(sum(name.endswith("README.md") for name in with_readmes[2]), 3)
        self.assertEqual(bundle_summary(self.verified)["file_count"], 4)
        self.assertEqual(len(bundle_summary(self.verified)["presets"]), 3)

    def test_extra_files_are_never_bundled_and_symlink_readme_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            preset, _ = self.rows[0]
            root = Path(temp) / preset["id"]
            root.mkdir()
            path = root / "setup.json"
            path.write_bytes(canonical_json(preset))
            (root / "private.bin").write_bytes(b"synthetic extra")
            (root / "README.md").write_text("Generic readme.")
            data = verify_bytes(build_bundle([(preset, path)], include_readme=True))
            self.assertFalse(any(name.endswith("private.bin") for name in data[2]))
            (root / "README.md").unlink()
            try:
                (root / "README.md").symlink_to(path)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation unsupported")
            with self.assertRaises(StudioError):
                build_bundle([(preset, path)], include_readme=True)

    def test_duplicate_preset_id_and_invalid_manifest_rejected(self):
        with self.assertRaises(StudioError):
            build_bundle([self.rows[0], self.rows[0]])
        changed = copy.deepcopy(self.rows[0][0])
        changed["safety"]["stop_on_auth_prompt"] = False
        with self.assertRaises(StudioError):
            build_bundle([(changed, self.rows[0][1])])

    def test_archive_member_traversal_absolute_backslash_unexpected_and_case(self):
        for name in ("../outside", "/absolute", r"presets\sample\setup.json",
                     "presets/calm-notifications/../../outside", "presets/calm-notifications/secret.txt",
                     "PRESETS/calm-notifications/setup.json"):
            with self.subTest(name=name):
                members = dict(self.members)
                members[name] = b"synthetic"
                with self.assertRaises(StudioError):
                    verify_bytes(self.repack(members))

    def test_archive_rejects_duplicate_names_symlinks_and_special_files(self):
        def modified_zip(mode=None, duplicate=False):
            data = io.BytesIO()
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                with zipfile.ZipFile(data, "w") as archive:
                    for name, payload in self.members.items():
                        info = zipfile.ZipInfo(name)
                        info.create_system = 3
                        info.external_attr = (mode if mode is not None and name != INDEX_NAME else stat.S_IFREG | 0o644) << 16
                        archive.writestr(info, payload)
                    if duplicate:
                        archive.writestr(INDEX_NAME, self.members[INDEX_NAME])
            return data.getvalue()
        for mode in (stat.S_IFLNK | 0o777, stat.S_IFIFO | 0o600, stat.S_IFDIR | 0o755):
            with self.subTest(mode=mode):
                with self.assertRaises(StudioError):
                    verify_bytes(modified_zip(mode=mode))
        with self.assertRaises(StudioError):
            verify_bytes(modified_zip(duplicate=True))

    def test_archive_rejects_missing_members_tampered_sizes_hashes_and_index_schema(self):
        payload = dict(self.members)
        name = next(name for name in payload if name.endswith("setup.json"))
        missing = dict(payload)
        del missing[name]
        corrupt = dict(payload)
        corrupt[name] += b" "
        index = copy.deepcopy(self.index)
        index["version"] = True
        malformed = dict(payload)
        malformed[INDEX_NAME] = canonical_json(index)
        bad_hash = copy.deepcopy(self.index)
        bad_hash["files"][0]["sha256"] = "0" * 64
        wrong = dict(payload)
        wrong[INDEX_NAME] = canonical_json(bad_hash)
        duplicate_index = dict(payload)
        duplicate_index[INDEX_NAME] = b'{"format":"first","format":"second"}'
        for case in (missing, corrupt, malformed, wrong, duplicate_index):
            with self.assertRaises(StudioError):
                verify_bytes(self.repack(case))

    def test_forged_hash_consistent_but_unsafe_manifest_is_revalidated(self):
        members = dict(self.members)
        index = copy.deepcopy(self.index)
        name = next(path for path in members if path.endswith("setup.json"))
        manifest = json.loads(members[name])
        manifest["steps"][0]["target"]["navigation_path"] = ["Settings", "Passcode"]
        data = canonical_json(manifest)
        members[name] = data
        index["files"] = [file_record(row["path"], data) if row["path"] == name else row for row in index["files"]]
        for row in index["presets"]:
            if row["id"] == manifest["id"]:
                row["manifest_sha256"] = digest(data)
        members[INDEX_NAME] = canonical_json(index)
        with self.assertRaises(StudioError):
            verify_bytes(self.repack(members))

    def test_corrupt_and_oversized_archives_are_refused(self):
        with self.assertRaises(StudioError):
            verify_bytes(self.archive[:-10])
        with self.assertRaises(StudioError):
            verify_bytes(b"prefix" + self.archive)
        with self.assertRaises(StudioError):
            verify_bytes(self.archive + b"trailing")
        oversized = dict(self.members)
        oversized[next(path for path in oversized if path.endswith("setup.json"))] = b"a" * (MAX_MANIFEST_BYTES + 1)
        with self.assertRaises(StudioError):
            verify_bytes(self.repack(oversized))
        corrupted = bytearray(self.archive)
        original = self.members[INDEX_NAME]
        location = self.archive.find(original)
        self.assertGreater(location, 0)
        corrupted[location] ^= 1
        with self.assertRaises(StudioError):
            verify_bytes(bytes(corrupted))

    def test_import_dry_run_conflict_and_success_are_safe(self):
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "presets"
            dry = import_bundle(self.verified, destination, dry_run=True)
            self.assertEqual(dry["written"], 0)
            self.assertFalse(destination.exists())
            actual = import_bundle(self.verified, destination)
            self.assertEqual(actual["written"], 3)
            for preset_id, expected in self.manifests.items():
                self.assertEqual(load_manifest(destination / preset_id)[0], expected)
            old = {path: path.read_bytes() for path in destination.glob("*/setup.json")}
            self.assertEqual(import_plan(self.verified, destination)["conflicts"], 3)
            with self.assertRaises(StudioError):
                import_bundle(self.verified, destination)
            self.assertEqual({path: path.read_bytes() for path in destination.glob("*/setup.json")}, old)

    def test_import_rolls_back_new_folders_on_local_write_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "presets"
            destination.mkdir()
            keep = destination / "unrelated"
            keep.mkdir()
            (keep / "marker").write_bytes(b"keep")
            original_link = os.link
            calls = 0

            def fail_second(source, target):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("synthetic write failure")
                return original_link(source, target)

            with mock.patch("studio_bundle.os.link", side_effect=fail_second):
                with self.assertRaises(StudioError):
                    import_bundle(self.verified, destination)
            self.assertEqual({path.name for path in destination.iterdir()}, {"unrelated"})
            self.assertEqual((keep / "marker").read_bytes(), b"keep")

    def test_conflicting_first_or_last_preset_never_partially_imports(self):
        for blocked in sorted(self.manifests):
            with self.subTest(blocked=blocked), tempfile.TemporaryDirectory() as temp:
                destination = Path(temp) / "presets"
                destination.mkdir()
                keep = destination / blocked
                keep.mkdir()
                (keep / "setup.json").write_bytes(b"existing bytes")
                with self.assertRaises(StudioError):
                    import_bundle(self.verified, destination)
                self.assertEqual({p.name for p in destination.iterdir()}, {blocked})
                self.assertEqual((keep / "setup.json").read_bytes(), b"existing bytes")

    def test_bundle_cli_create_verify_import_and_dry_run(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "bundle.zip"
            tool = ROOT / "scripts" / "preset_studio.py"

            def run(*args, code=0):
                result = subprocess.run([sys.executable, "-B", str(tool), *map(str, args)],
                                        cwd=root, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, code, result.stderr.decode("utf-8"))
                return json.loads(result.stdout) if result.stdout.startswith(b"{") else result.stdout

            run("bundle", "create", "--output", archive)
            self.assertEqual(archive.read_bytes(), self.archive)
            self.assertEqual(run("bundle", "verify", archive)["file_count"], 4)
            target = root / "restored"
            self.assertEqual(run("bundle", "import", archive, "--destination", target, "--dry-run")["written"], 0)
            self.assertFalse(target.exists())
            self.assertEqual(run("bundle", "import", archive, "--destination", target)["written"], 3)
            self.assertEqual(run("bundle", "import", archive, "--destination", target, "--dry-run", code=1)["conflicts"], 3)
