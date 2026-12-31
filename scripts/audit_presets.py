#!/usr/bin/env python3
"""Audit every unique pair of bundled iOS presets offline, without applying them."""

import argparse
import json
import sys
from itertools import combinations
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from compare_presets import compare, load_manifest
from report_preset_diff import REVIEW, SAFETY, STANDARD, classify, render

PRESETS = Path(__file__).resolve().parents[1] / "presets"
CLASSES = {SAFETY: "safety", STANDARD: "standard", REVIEW: "manual_review"}
COLUMNS = ("changes", "safety", "standard", "manual_review", "candidate_confirmations")


def discover(root):
    if not root.is_dir():
        raise ValueError(f"not a presets directory: {root}")
    manifests = {}
    for path in sorted(root.glob("*/setup.json")):
        if not path.is_file():
            raise ValueError(f"not a regular manifest file: {path}")
        try:
            manifest = load_manifest(path)
        except (OSError, ValueError, RecursionError) as exc:
            raise ValueError(f"{path}: {exc}") from exc
        key = manifest["id"]
        if key in manifests:
            raise ValueError(f"duplicate preset id: {key}")
        manifests[key] = manifest
    if not manifests:
        raise ValueError(f"no */setup.json files in {root}")
    return manifests


def audit(manifests, details=False):
    """Each unordered pair occurs once, oriented from lower to higher preset ID."""
    ids = sorted(manifests)
    totals = dict.fromkeys(COLUMNS, 0)
    pairs = []
    for left, right in combinations(ids, 2):
        before, after = manifests[left], manifests[right]
        records = list(compare(before, after))
        used = {step["parameter_ref"] for m in (before, after) for step in m["steps"]
                if "parameter_ref" in step}
        counts = dict.fromkeys(COLUMNS, 0)
        counts["changes"] = len(records)
        for record in records:
            group = classify(record, used)
            counts[CLASSES.get(group, "manual_review")] += 1
        # This is a count of all explicit gates in the candidate, not just diffs
        # that touch a gate, and not additional manual/user checkpoints.
        counts["candidate_confirmations"] = sum(s["requires_confirmation"] for s in after["steps"])
        pair = {"before": left, "after": right, "counts": counts}
        if details:
            pair["report"] = render(before, after, records)
        pairs.append(pair)
        for name in COLUMNS:
            totals[name] += counts[name]
    return {"preset_ids": ids, "pair_count": len(pairs), "pairs": pairs, "totals": totals}


def markdown(result):
    lines = [
        "# Bundled preset audit", "",
        f"{len(result['preset_ids'])} presets; {result['pair_count']} unique pairs. "
        "Read-only: no preset was applied and no approval is granted.", "",
        "Pairs run from lower to higher preset ID. Confirmations count flagged steps "
        "in the candidate, once per pair (not unique across the batch).", "",
        "| Before | Candidate | Changes | Safety | Standard | Manual review | Candidate confirmations |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]

    def cells(counts):
        return " | ".join(str(counts[k]) for k in COLUMNS)

    for pair in result["pairs"]:
        lines.append(f"| {pair['before']} | {pair['after']} | {cells(pair['counts'])} |")
    lines.append(f"| **Total** | | {cells(result['totals'])} |")
    for pair in result["pairs"]:
        if "report" in pair:
            lines.extend(["", "---", "", pair["report"]])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="Exit 1 for an invalid or empty manifest collection.")
    parser.add_argument("--presets-dir", type=Path, default=PRESETS,
                        help="Discover immediate */setup.json files (default: bundled presets)")
    parser.add_argument("--format", choices=("json", "markdown"), default="json",
                        help="Output format (default: json)")
    parser.add_argument("--details", action="store_true",
                        help="Append the full Markdown change report for each pair (Markdown only)")
    args = parser.parse_args(argv)
    if args.details and args.format != "markdown":
        parser.error("--details requires --format markdown")
    try:
        result = audit(discover(args.presets_dir), args.details)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 1
    print(markdown(result) if args.format == "markdown" else
          json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
