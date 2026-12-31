#!/usr/bin/env python3
"""Export an offline preset bundle, or verify one without extracting it.

    python3 scripts/export_preset.py export presets/minimal-home minimal-home.zip
    python3 scripts/export_preset.py verify minimal-home.zip

A bundle contains files/<relative path> plus manifest.json with the SHA-256
of each file. These checks detect inconsistency, not provenance or authorship.
"""

import argparse
import hashlib
import json
import os
import stat
import sys
import tempfile
from pathlib import Path, PureWindowsPath
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from validate_setup import validate_manifest


FORMAT = "ios-setup-preset-bundle-v1"
MANIFEST = "manifest.json"
PREFIX = "files/"
CHUNK = 128 * 1024
JSON_LIMIT = 8 * 1024 * 1024


def check_path(name):
    """ZIP paths are relative slash-separated names, on every host."""
    if (not name or "\\" in name or ":" in name or "\x00" in name
            or any(piece in ("", ".", "..") for piece in name.split("/"))
            or PureWindowsPath(name).drive):
        raise ValueError(f"unsafe member name: {name!r}")


def checked_setup(data, path=None):
    if len(data) > JSON_LIMIT:
        raise ValueError("setup.json exceeds 8 MiB")
    try:
        setup = json.loads(data.decode("utf-8"))
        errors = validate_manifest(setup, source_path=path)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError(f"invalid setup.json: {exc}") from exc
    if errors:
        raise ValueError("invalid setup.json: " + "; ".join(errors))
    return setup["id"]


def payloads(root):
    def on_error(exc):
        raise exc

    for base, dirs, names in os.walk(root, onerror=on_error, followlinks=False):
        for name in names:
            path = Path(base) / name
            if stat.S_ISREG(path.lstat().st_mode):
                rel = path.relative_to(root).as_posix()
                check_path(rel)
                yield rel


def open_regular(path):
    # Do not follow final symlinks or block on a FIFO in a changing directory.
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError(f"expected regular file: {path}")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    stream = os.fdopen(os.open(path, flags | getattr(os, "O_NONBLOCK", 0)), "rb")
    if not os.path.samestat(before, os.fstat(stream.fileno())):
        stream.close()
        raise ValueError(f"file changed during export: {path}")
    return stream


def regular_member(name):
    info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | 0o644) << 16
    info.compress_type = ZIP_STORED  # deterministic across zlib versions
    return info


def digest_stream(src, dst=None):
    digest = hashlib.sha256()
    for chunk in iter(lambda: src.read(CHUNK), b""):
        digest.update(chunk)
        if dst is not None:
            dst.write(chunk)
    return digest.hexdigest()


def verify(path):
    """Check the complete inventory, file digests and actual preset semantics."""
    actual = {}
    with open_regular(path) as file, ZipFile(file) as archive:
        names = set()
        for entry in archive.infolist():
            name = entry.orig_filename
            check_path(name)
            if name in names:
                raise ValueError(f"duplicate member: {name}")
            names.add(name)
            if (entry.compress_type != ZIP_STORED
                    or not stat.S_ISREG(entry.external_attr >> 16)):
                raise ValueError(f"not a stored regular file: {name}")
            if name == MANIFEST:
                continue
            if not name.startswith(PREFIX):
                raise ValueError(f"unexpected member: {name}")
            with archive.open(entry) as src:
                actual[name[len(PREFIX):]] = digest_stream(src)

        if MANIFEST not in names or "setup.json" not in actual:
            raise ValueError("missing manifest.json or files/setup.json")

        def read_json_bytes(name):
            if archive.getinfo(name).file_size > JSON_LIMIT:
                raise ValueError(f"{name} exceeds 8 MiB")
            return archive.read(name)

        preset_id = checked_setup(read_json_bytes(PREFIX + "setup.json"))
        manifest = json.loads(read_json_bytes(MANIFEST).decode("utf-8"))
        if manifest != {"format": FORMAT, "preset_id": preset_id, "files": actual}:
            raise ValueError("bundle manifest does not match archive contents")
    return preset_id


def export(root, output):
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise ValueError("source must be a directory, not a symlink")
    root = root.resolve()
    dest = output.parent.resolve() / output.name
    if dest == root or root in dest.parents:
        raise ValueError("output must be outside the preset")
    if dest.is_symlink() or dest.exists():
        raise ValueError(f"output already exists: {dest}")
    with open_regular(root / "setup.json") as src:
        preset_id = checked_setup(src.read(JSON_LIMIT + 1), root / "setup.json")
    # The source remains untouched. Only publish the fully verified temporary
    # file, without clobbering any output created concurrently.
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        pending = Path(tmp) / "pending.zip"
        hashes = {}
        with ZipFile(pending, "w") as archive:
            for rel in sorted(payloads(root)):
                with open_regular(root / rel) as src:
                    member = regular_member(PREFIX + rel)
                    member.file_size = os.fstat(src.fileno()).st_size
                    with archive.open(member, "w") as dst:
                        hashes[rel] = digest_stream(src, dst)
            record = {"format": FORMAT, "preset_id": preset_id, "files": hashes}
            archive.writestr(regular_member(MANIFEST),
                             (json.dumps(record, sort_keys=True) + "\n").encode("utf-8"))
        verify(pending)
        os.link(pending, dest)
    return preset_id


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    pack = commands.add_parser("export", help="package a validated preset directory")
    pack.add_argument("preset", type=Path)
    pack.add_argument("archive", type=Path, help="new output file outside the preset")
    check = commands.add_parser("verify", help="verify the bundle without extracting files")
    check.add_argument("archive", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            preset_id = export(args.preset, args.archive)
        else:
            preset_id = verify(args.archive)
    except (OSError, ValueError, RuntimeError, BadZipFile) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    print(f"OK   {args.archive} ({preset_id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
