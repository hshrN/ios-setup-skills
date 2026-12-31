#!/usr/bin/env python3
"""Import one local preset directory; never execute its steps (Python 3.9+)."""

import argparse
import shutil
import stat
import sys
from pathlib import Path

from validate_setup import PRESETS_DIR, SLUG_RE, validate_file


def validate(directory):
    manifest = directory / "setup.json"
    if not stat.S_ISREG(manifest.lstat().st_mode):
        raise ValueError("setup.json must be a regular file, not a link or device")
    try:
        ok, errors = validate_file(manifest)
    except (TypeError, RecursionError) as exc:
        # The existing validator can encounter unhashable JSON enum values.
        raise ValueError(f"invalid setup.json: {exc}") from exc
    if not ok:
        raise ValueError("invalid setup.json:\n  " + "\n  ".join(errors))


def check_entries(directory, names):
    """copytree callback: reject links and special files rather than reading them."""
    for name in names:
        path = Path(directory) / name
        mode = path.lstat().st_mode
        if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            raise ValueError(f"not a plain file or directory: {path}")
    return ()


def import_preset(source, root, force=False):
    if source.is_symlink() or not source.is_dir():
        raise ValueError(f"source must be an existing, non-symlink directory: {source}")
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"presets root must be an existing, non-symlink directory: {root}")

    source, root = source.resolve(), root.resolve()
    # Use only one validated path component. validate_file checks the manifest
    # id against the directory name, so untrusted JSON never supplies a path.
    if not SLUG_RE.fullmatch(source.name):
        raise ValueError("source directory name must be a lowercase kebab-case preset id")
    dest = root / source.name
    if source == root or source in root.parents or dest == source or dest in source.parents:
        raise ValueError("source and destination directories overlap")
    validate(source)

    def check_destination():
        if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
            raise ValueError(f"destination is not a plain directory: {dest}")
        if dest.exists() and not force:
            raise ValueError(f"destination already exists: {dest}; use --force to replace it")

    # This directory both serializes imports of one id and keeps renames on the
    # destination filesystem. Never remove a transaction left by another run.
    txn = root / (".import-" + source.name)
    try:
        txn.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise ValueError(f"an active or unfinished import exists at {txn}") from exc
    staged = txn / "incoming" / source.name
    previous = txn / "previous"
    try:
        check_destination()
        shutil.copytree(source, staged, symlinks=True, ignore=check_entries)
        validate(staged)
        check_destination()
        if force and dest.exists():
            dest.rename(previous)
        try:
            staged.rename(dest)
        except BaseException:
            if previous.exists():
                previous.rename(dest)
            raise
        if previous.exists():
            shutil.rmtree(previous)
    finally:
        # If restoring (or cleaning up) the old directory itself failed, leave
        # it at a predictable location for manual recovery instead of deleting it.
        if not previous.exists():
            shutil.rmtree(txn)
    return dest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path, help="local preset directory named for its manifest id")
    parser.add_argument("--presets-root", type=Path, default=PRESETS_DIR,
                        help="existing destination directory (default: repository presets/)")
    parser.add_argument("--force", action="store_true", help="replace an existing preset")
    args = parser.parse_args(argv)
    try:
        dest = import_preset(args.source, args.presets_root, args.force)
    except (ValueError, OSError) as exc:
        print(f"Import failed: {exc}", file=sys.stderr)
        return 1
    print(f"Imported {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
