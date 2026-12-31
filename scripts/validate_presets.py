#!/usr/bin/env python3
"""Validate a batch of iOS setup manifests and print a JSON report; never apply presets."""

import argparse
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from validate_setup import PRESETS_DIR, validate_file


def validate_batch(targets, batch_errors):
    """Use a stable display path per row, independent of discovery order."""
    results = []
    valid = 0
    for name, path in sorted(targets.items()):
        try:
            if not path.is_file():
                ok, errors = False, ["Manifest is missing or not a regular file"]
            else:
                ok, errors = validate_file(path)
        except TypeError as exc:
            # This validator revision attempts set lookup for some enum fields.
            if "unhashable type" not in str(exc):
                raise
            ok, errors = False, ["Invalid array or object in a scalar manifest field"]
        except (OSError, RecursionError) as exc:
            ok, errors = False, [str(exc)]
        results.append({"path": name, "status": "valid" if ok else "invalid", "errors": errors})
        valid += int(ok)
    return {
        "results": results,
        "totals": {"total": len(results), "valid": valid, "invalid": len(results) - valid},
        "errors": batch_errors,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Exit 0 for a nonempty, all-valid batch; 1 for invalid, empty or failed batches.",
    )
    parser.add_argument("paths", nargs="*", type=Path, help="Explicit manifest files")
    parser.add_argument("--presets-dir", type=Path,
                        help="Discover */setup.json under this directory (default: bundled presets)")
    parser.add_argument("--output", type=Path, help="Also write the same JSON to a new file")
    args = parser.parse_args(argv)
    if args.paths and args.presets_dir is not None:
        parser.error("choose explicit manifests or --presets-dir, not both")

    targets = {}
    errors = []
    if args.paths:
        targets = {p.as_posix(): p for p in args.paths}
    else:
        root = args.presets_dir if args.presets_dir is not None else PRESETS_DIR
        try:
            # iterdir also reports a missing/unreadable root instead of hiding it
            # behind an apparently successful empty glob.
            for folder in root.iterdir():
                manifest = folder / "setup.json"
                if folder.is_dir() and (manifest.exists() or manifest.is_symlink()):
                    targets[manifest.relative_to(root).as_posix()] = manifest
            if not targets:
                errors.append("No setup.json files found.")
        except OSError as exc:
            errors.append(str(exc))

    report = validate_batch(targets, errors)
    document = json.dumps(report, indent=2, sort_keys=True) + "\n"
    sys.stdout.write(document)
    if args.output is not None:
        try:
            # Protect even a missing explicit input from becoming the report.
            if any(args.output.resolve() == p.resolve() for p in targets.values()):
                raise ValueError("output path is an input manifest")
            # Exclusive creation also protects other inputs, hard links and symlinks.
            with args.output.open("x", encoding="utf-8", newline="\n") as f:
                f.write(document)
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"Cannot write report: {exc}", file=sys.stderr)
            return 1
    return int(bool(errors or report["totals"]["invalid"]))


if __name__ == "__main__":
    raise SystemExit(main())
