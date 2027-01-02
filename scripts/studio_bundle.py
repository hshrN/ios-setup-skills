from __future__ import annotations

import io
import os
import stat
import struct
import tempfile
import zipfile
import zlib
from pathlib import Path

from studio_manifest import (
    MAX_MANIFEST_BYTES, MAX_PRESETS, StudioError, atomic_output, canonical_json,
    digest, read_json_bytes, read_regular, require_manifest, schema_document,
)
from validate_setup import SLUG_RE

MAX_BUNDLE_BYTES = 64 * 1024 * 1024
MAX_MEMBERS = 2 * MAX_PRESETS + 1
INDEX_NAME = "bundle.json"
FORMAT = "ios-setup-studio-bundle"
HEX = frozenset("0123456789abcdef")


def file_record(name, data):
    return {"path": name, "bytes": len(data), "sha256": digest(data)}


def valid_slug(value):
    return isinstance(value, str) and SLUG_RE.fullmatch(value) is not None and len(value) <= 100


def valid_member_name(name):
    if name == INDEX_NAME:
        return True
    parts = name.split("/")
    return (len(parts) == 3 and parts[0] == "presets" and valid_slug(parts[1])
            and parts[2] in ("setup.json", "README.md"))


def zip_bytes(members):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for name, data in sorted(members.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, data)
    return result.getvalue()


def build_bundle(rows, *, include_readme=False):
    if not 1 <= len(rows) <= MAX_PRESETS:
        raise StudioError(f"Choose 1 to {MAX_PRESETS} presets")
    schema = schema_document()
    members, entries, known = {}, [], set()
    rows = [(require_manifest(manifest, schema=schema), path) for manifest, path in rows]
    for manifest, path in sorted(rows, key=lambda row: row[0]["id"]):
        preset_id = manifest["id"]
        if not valid_slug(preset_id) or preset_id in known:
            raise StudioError("Bundle preset IDs must be distinct valid slugs")
        known.add(preset_id)
        folder = f"presets/{preset_id}/"
        payload = canonical_json(manifest)
        if len(payload) > MAX_MANIFEST_BYTES:
            raise StudioError("Canonical manifest is too large")
        members[folder + "setup.json"] = payload
        entries.append({"id": preset_id, "version": manifest["version"],
                        "manifest_sha256": digest(payload)})
        if include_readme:
            path = Path(path)
            if path.name != "setup.json" or path.parent.is_symlink():
                raise StudioError("README inclusion requires a real preset directory")
            readme = read_regular(path.parent / "README.md")
            try:
                readme.decode("utf-8")
            except UnicodeError as exc:
                raise StudioError("README must be UTF-8") from exc
            members[folder + "README.md"] = readme
    index = {"format": FORMAT, "version": 1, "presets": entries,
             "files": [file_record(name, data) for name, data in sorted(members.items())]}
    members[INDEX_NAME] = canonical_json(index)
    if sum(map(len, members.values())) > MAX_BUNDLE_BYTES:
        raise StudioError("Bundle contents exceed the total byte limit")
    data = zip_bytes(members)
    if len(data) > MAX_BUNDLE_BYTES:
        raise StudioError("Bundle archive exceeds the byte limit")
    verify_bytes(data)
    return data


def verify_index(index, members):
    if not isinstance(index, dict) or set(index) != {"format", "version", "presets", "files"}:
        raise StudioError("Bundle index has incorrect keys")
    if index["format"] != FORMAT or type(index["version"]) is not int or index["version"] != 1:
        raise StudioError("Unsupported bundle format or version")
    entries, files = index["presets"], index["files"]
    if (not isinstance(entries, list) or not 1 <= len(entries) <= MAX_PRESETS
            or not isinstance(files, list) or not 1 <= len(files) <= MAX_MEMBERS - 1):
        raise StudioError("Bundle index has invalid collection sizes")
    listed = {}
    for row in files:
        if not isinstance(row, dict) or set(row) != {"path", "bytes", "sha256"}:
            raise StudioError("Malformed bundle file record")
        path = row["path"]
        if not isinstance(path, str) or path == INDEX_NAME or not valid_member_name(path) or path in listed:
            raise StudioError("Invalid or duplicate bundle file record")
        size, sha = row["bytes"], row["sha256"]
        if type(size) is not int or not 0 <= size <= MAX_MANIFEST_BYTES:
            raise StudioError("Invalid bundle file size declaration")
        if not isinstance(sha, str) or len(sha) != 64 or not set(sha) <= HEX:
            raise StudioError("Invalid bundle hash declaration")
        listed[path] = row
    if set(listed) != set(members) - {INDEX_NAME}:
        raise StudioError("Bundle file index does not match the archive")
    for path, row in listed.items():
        if file_record(path, members[path]) != row:
            raise StudioError("Bundle file size or SHA-256 mismatch")

    schema = schema_document()
    result = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"id", "version", "manifest_sha256"}:
            raise StudioError("Malformed bundle preset record")
        preset_id = entry["id"]
        if not valid_slug(preset_id) or preset_id in result:
            raise StudioError("Invalid or duplicate bundle preset ID")
        name = f"presets/{preset_id}/setup.json"
        if name not in members:
            raise StudioError("Bundle is missing a preset manifest")
        data = members[name]
        if digest(data) != entry["manifest_sha256"]:
            raise StudioError("Bundle manifest SHA-256 mismatch")
        manifest = require_manifest(read_json_bytes(data), expected_id=preset_id, schema=schema)
        if manifest["version"] != entry["version"]:
            raise StudioError("Bundle manifest version mismatch")
        result[preset_id] = manifest
        readme = f"presets/{preset_id}/README.md"
        if readme in members:
            try:
                members[readme].decode("utf-8")
            except UnicodeError as exc:
                raise StudioError("Bundle README must be UTF-8") from exc
    if {name.split("/")[1] for name in listed} != set(result):
        raise StudioError("Bundle contains files for an unlisted preset")
    return result


def verify_bytes(data):
    if not isinstance(data, bytes) or len(data) > MAX_BUNDLE_BYTES or len(data) < 22:
        raise StudioError("Invalid or oversized ZIP archive")
    if data[:4] != b"PK\x03\x04" or data[-22:-18] != b"PK\x05\x06":
        raise StudioError("Expected an ordinary ZIP without appended or prepended content")
    end = struct.unpack("<4s4H2LH", data[-22:])
    if end[1] or end[2] or end[3] != end[4] or end[7] != 0:
        raise StudioError("Multi-disk, commented or ZIP64 bundles are not supported")
    if end[5] + end[6] != len(data) - 22:
        raise StudioError("Invalid ZIP central directory boundary")
    members, folded, offsets = {}, set(), set()
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as archive:
            infos = archive.infolist()
            if not 2 <= len(infos) <= MAX_MEMBERS or len(infos) != end[4]:
                raise StudioError("ZIP member count outside allowed bounds")
            total = 0
            declared = set()
            for info in infos:
                name = info.filename
                if (info.orig_filename != name or not valid_member_name(name)
                        or name in declared or name.casefold() in folded or info.header_offset in offsets):
                    raise StudioError("Unsafe, duplicate or unexpected ZIP member")
                declared.add(name)
                folded.add(name.casefold())
                offsets.add(info.header_offset)
                mode = stat.S_IFMT(info.external_attr >> 16)
                if info.is_dir() or info.external_attr & 0x10 or mode not in (0, stat.S_IFREG):
                    raise StudioError("ZIP members must be ordinary files; links and special files are rejected")
                if info.flag_bits & 1:
                    raise StudioError("Encrypted ZIP members are not supported")
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise StudioError("Unsupported ZIP compression")
                if (info.file_size > MAX_MANIFEST_BYTES or info.compress_size > MAX_BUNDLE_BYTES
                        or info.file_size > 1000 * max(1, info.compress_size)):
                    raise StudioError("ZIP member size or compression ratio exceeds the limit")
                total += info.file_size
                if total > MAX_BUNDLE_BYTES:
                    raise StudioError("ZIP uncompressed total exceeds the limit")
            if INDEX_NAME not in declared or min(offsets) != 0:
                raise StudioError("Missing bundle index or unexpected ZIP prefix")
            for info in infos:
                with archive.open(info) as handle:
                    content = handle.read(MAX_MANIFEST_BYTES + 1)
                    if len(content) != info.file_size or handle.read(1):
                        raise StudioError("ZIP member does not match its declared length")
                members[info.filename] = content
    except StudioError:
        raise
    except (zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError, OSError, EOFError, ValueError) as exc:
        raise StudioError("Unreadable or corrupted ZIP bundle") from exc
    index = read_json_bytes(members[INDEX_NAME])
    manifests = verify_index(index, members)
    return index, manifests, members


def load_bundle(path):
    return verify_bytes(read_regular(path, limit=MAX_BUNDLE_BYTES))


def bundle_summary(verified):
    index, manifests, members = verified
    return {"valid": True, "format": index["format"], "version": index["version"],
            "presets": [{"id": key, "version": manifests[key]["version"],
                         "manifest_sha256": digest(members[f"presets/{key}/setup.json"])}
                        for key in sorted(manifests)],
            "file_count": len(members), "uncompressed_bytes": sum(map(len, members.values())),
            "execution": "no_presets_applied"}


def import_plan(verified, destination):
    destination = Path(destination)
    if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
        raise StudioError("Destination must be a non-symlink directory")
    if not destination.exists() and not destination.parent.is_dir():
        raise StudioError("Destination parent does not exist")
    _, manifests, _ = verified
    entries = []
    for preset_id in sorted(manifests):
        if not valid_slug(preset_id):
            raise StudioError("Invalid preset id in import plan")
        path = destination / preset_id
        conflict = path.exists() or path.is_symlink()
        entries.append({"id": preset_id, "status": "conflict" if conflict else "new"})
    return {"presets": entries, "conflicts": sum(row["status"] == "conflict" for row in entries),
            "execution": "no_presets_applied"}


def import_bundle(verified, destination, *, dry_run=False):
    destination = Path(destination)
    index, _, members = verified
    manifests = verify_index(index, members)
    verified = (index, manifests, members)
    plan = import_plan(verified, destination)
    if dry_run:
        return {**plan, "written": 0, "dry_run": True}
    if plan["conflicts"]:
        raise StudioError("Destination already contains a preset ID; no files were written")
    index, manifests, members = verified
    made_root = not destination.exists()
    if made_root:
        destination.mkdir()
    created = []
    try:
        with tempfile.TemporaryDirectory(prefix=".studio-import-", dir=destination) as stage:
            stage = Path(stage)
            for preset_id in sorted(manifests):
                (stage / preset_id).mkdir()
                for basename in ("setup.json", "README.md"):
                    key = f"presets/{preset_id}/{basename}"
                    if key in members:
                        (stage / preset_id / basename).write_bytes(members[key])
            for preset_id in sorted(manifests):
                target = destination / preset_id
                target.mkdir()
                written = []
                created.append((target, written))
                for child in sorted((stage / preset_id).iterdir()):
                    output = target / child.name
                    os.link(child, output)
                    written.append((output, output.stat().st_ino, output.stat().st_dev))
    except (OSError, ValueError) as exc:
        failed_cleanup = False
        for folder, written in reversed(created):
            for path, inode, device in reversed(written):
                try:
                    info = path.lstat()
                    if (info.st_ino, info.st_dev) != (inode, device):
                        failed_cleanup = True
                    else:
                        path.unlink()
                except OSError:
                    failed_cleanup = True
            try:
                folder.rmdir()
            except OSError:
                failed_cleanup = True
        if made_root:
            try:
                destination.rmdir()
            except OSError:
                failed_cleanup = True
        suffix = "; inspect destination because some cleanup could not finish" if failed_cleanup else "; no imported folders were retained"
        raise StudioError("Bundle import could not finish" + suffix) from exc
    return {**plan, "written": len(manifests), "dry_run": False}
