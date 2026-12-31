#!/usr/bin/env python3
"""Compare two iOS setup manifests offline without applying either preset."""

import argparse
import json
import math
import sys
from pathlib import Path

if __name__ == "__main__":
    # Comparing manifests should also work from a read-only checkout without
    # creating a local scripts/__pycache__ as a side effect.
    sys.dont_write_bytecode = True

from validate_setup import validate_manifest


def finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite numbers are not supported")
    return value


def load_manifest(path):
    data = json.loads(path.read_text(encoding="utf-8"), parse_float=finite_float,
                      parse_constant=finite_float)
    try:
        errors = validate_manifest(data, source_path=path)
    except TypeError as exc:
        # The pinned validator looks up several enums in sets. A JSON array
        # or object in such a field is invalid, not a comparison result.
        if "unhashable type" not in str(exc):
            raise
        raise ValueError("invalid manifest: expected a scalar instead of an array or object") from exc
    if errors:
        raise ValueError("; ".join(errors))
    return data


MISSING = object()


def field_changes(before, after, path):
    """Yield leaf changes; added/removed subtrees appear once with their value."""
    if before is MISSING:
        yield {"op": "add", "path": path, "after": after}
    elif after is MISSING:
        yield {"op": "remove", "path": path, "before": before}
    elif isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(before.keys() | after.keys()):
            yield from field_changes(before.get(key, MISSING), after.get(key, MISSING), path + [key])
    elif isinstance(before, list) and isinstance(after, list):
        for i in range(max(len(before), len(after))):
            old = before[i] if i < len(before) else MISSING
            new = after[i] if i < len(after) else MISSING
            yield from field_changes(old, new, path + [i])
    elif type(before) is not type(after) or before != after:
        yield {"op": "replace", "path": path, "before": before, "after": after}


def compare(before, after):
    """Walk all fields. Match steps by validated unique ID, not array offset."""
    for key in sorted(before.keys() | after.keys()):
        if key != "steps":
            yield from field_changes(before.get(key, MISSING), after.get(key, MISSING), [key])
            continue

        old_steps = {step["id"]: step for step in before["steps"]}
        new_steps = {step["id"]: step for step in after["steps"]}
        if list(old_steps) != list(new_steps):
            yield {"op": "order", "path": ["steps"], "before": list(old_steps), "after": list(new_steps)}
        yield from field_changes(old_steps, new_steps, ["steps"])


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=("Prints a JSON array ([] if identical). Paths are arrays of keys or indices; "
                "under steps, the first key is a step ID. An order record lists step IDs in "
                "execution order. Exit 0 for a completed comparison, 1 for invalid inputs."),
    )
    parser.add_argument("before", type=Path, help="Original setup.json path")
    parser.add_argument("after", type=Path, help="Candidate setup.json path")
    args = parser.parse_args(argv)
    manifests = []
    for path in (args.before, args.after):
        try:
            manifests.append(load_manifest(path))
        except (OSError, ValueError, RecursionError) as exc:
            print(f"FAIL {path}: {exc}", file=sys.stderr)
    if len(manifests) != 2:
        return 1

    print(json.dumps(list(compare(*manifests)), indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
