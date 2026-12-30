#!/usr/bin/env python3
"""Render a local Markdown report from a validated preset and a run log."""

import argparse
import json
import re
import sys
from pathlib import Path

from validate_setup import validate_manifest


STATUSES = ("verified", "already_set", "skipped", "blocked", "failed")
MANUAL_ACTIONS = ("manual_step", "ask_user")


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f"Cannot read {path}: {exc}") from exc


def read_results(log, step_ids):
    if not isinstance(log, dict) or log.get("mode") not in ("dry_run", "applied"):
        raise ValueError("mode must be dry_run or applied")
    ios = log.get("observed_ios_version")
    if not isinstance(ios, str) or not ios.strip():
        raise ValueError("observed_ios_version must be a nonempty string")
    if not isinstance(log.get("results"), list):
        raise ValueError("results must be a list")
    by_id = {}
    for i, result in enumerate(log["results"]):
        if not isinstance(result, dict):
            raise ValueError(f"results[{i}] must be an object")
        key = result.get("step_id")
        if not isinstance(key, str) or key not in step_ids:
            raise ValueError(f"results[{i}]: unknown step_id {key!r}")
        if key in by_id:
            raise ValueError(f"results[{i}]: duplicate step_id {key!r}")
        if result.get("status") not in STATUSES:
            raise ValueError(f"results[{i}]: invalid status {result.get('status')!r}")
        if "note" in result and not isinstance(result["note"], str):
            raise ValueError(f"results[{i}]: note must be a string")
        by_id[key] = result
    return by_id


def literal(value):
    """Keep log and manifest data in single-line Markdown code spans."""
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    value = " ".join(value.split())
    if not value:
        return "(empty)"
    fence = "`" * (1 + max((len(run) for run in re.findall(r"`+", value)), default=0))
    # Surrounding spaces are removed by Markdown; they separate adjacent backticks.
    pad = " " if value.startswith("`") or value.endswith("`") else ""
    return f"{fence}{pad}{value}{pad}{fence}"


def render(manifest, log):
    steps = manifest["steps"]
    results = read_results(log, {step["id"] for step in steps})
    buckets = {status: [] for status in STATUSES}
    follow_ups, rollback = [], []
    for step in steps:
        key = step["id"]
        label = f"{literal(key)}: {literal(step['title'])}"
        entry = results.get(key)
        status = entry["status"] if entry else "not reported"
        if entry:
            buckets[status].append(f"- {label}")
            for field, heading in (("observed_state", "Observed"), ("note", "Note")):
                if field in entry:
                    buckets[status].append(f"  - {heading}: {literal(entry[field])}")
        if status not in ("verified", "already_set") or step["action"] in MANUAL_ACTIONS:
            why = [status]
            if step["action"] in MANUAL_ACTIONS:
                why.append("manual/user action")
            follow_ups.append(f"- {label} ({'; '.join(why)})")
        if status == "verified":
            rollback.append(f"- {literal(key)}: {literal(step['rollback'])}")

    lines = [
        "# iOS setup execution report", "",
        f"Preset: {literal(manifest['title'])} ({literal(manifest['id'])}, version {literal(manifest['version'])})",
        f"\nMode: {literal(log['mode'])}", f"\nObserved iOS: {literal(log['observed_ios_version'])}", "",
        ("Dry run: logged observations only; no changes were applied."
         if log["mode"] == "dry_run" else "Applied run: statuses are reported by the log, not independently verified."),
        "", "## Summary", "",
    ]
    for status in STATUSES:
        count = sum(r["status"] == status for r in results.values())
        lines.append(f"- {status}: {count}")
    lines.append(f"- not reported: {len(steps) - len(results)}")
    for status in STATUSES:
        lines.extend(["", f"## {status}", "", *(buckets[status] or ["None."])])
    lines.extend(["", "## Unverified and manual steps", "", *(follow_ups or ["None."]),
                  "", "## Rollback notes", "",
                  "Manifest guidance for steps logged as verified. Reference only; this report performs no rollback.",
                  "", *(rollback or ["None."])])
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="path to the preset setup.json")
    parser.add_argument("run_log", type=Path, help="path to the JSON run-status log")
    parser.add_argument("--output", type=Path, help="write UTF-8 Markdown here instead of stdout")
    args = parser.parse_args(argv)
    try:
        manifest = read_json(args.manifest)
        errors = validate_manifest(manifest, source_path=args.manifest)
        if errors:
            raise ValueError("Invalid manifest: " + "; ".join(errors))
        report = render(manifest, read_json(args.run_log))
        if args.output is None:
            sys.stdout.buffer.write(report.encode("utf-8"))
        else:
            if args.output.exists() and any(args.output.samefile(p) for p in (args.manifest, args.run_log)):
                raise ValueError("--output cannot overwrite either input")
            args.output.write_bytes(report.encode("utf-8"))
    except (OSError, ValueError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
