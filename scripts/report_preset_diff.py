#!/usr/bin/env python3
"""Report changes between two validated iOS presets without applying them."""

import argparse
import json
import re
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from compare_presets import compare, load_manifest


SAFETY = "Safety-affecting changes"
STANDARD = "Standard changes"
REVIEW = "Manual review required"


def code(value):
    """Single-line Markdown code span, even for newline/backtick-containing keys."""
    value = json.dumps(str(value), ensure_ascii=True)[1:-1]
    fence = "`" * (1 + max((len(x) for x in re.findall(r"`+", value)), default=0))
    return f"{fence} {value} {fence}"


def classify(record, used_parameters):
    """Only known descriptive fields get the standard classification."""
    path = record.get("path")
    op = record.get("op")
    if not isinstance(path, list) or not path or not isinstance(path[0], str):
        return REVIEW
    if not all(type(key) in (int, str) for key in path):
        return REVIEW
    operands = {"add": {"after"}, "remove": {"before"}, "replace": {"before", "after"},
                "order": {"before", "after"}}
    if not isinstance(op, str) or op not in operands or set(record) != operands[op] | {"op", "path"}:
        return REVIEW
    if op == "order":
        return (SAFETY if path == ["steps"] and all(isinstance(record[k], list) and
                all(isinstance(x, str) for x in record[k]) for k in ("before", "after")) else REVIEW)
    root, *tail = path
    if root in {"title", "id", "version", "category", "summary", "author"} and not tail:
        return STANDARD
    if root == "tags" and (not tail or (len(tail) == 1 and type(tail[0]) is int)):
        return STANDARD
    if root in {"safety", "platform", "driver_requirements"} and len(tail) == 1 and tail[0] in {
        "safety": {"allow_app_deletion", "default_app_cleanup", "requires_preflight_plan",
                   "stop_on_auth_prompt", "privacy_redacted"},
        "platform": {"target_os", "host_os", "bridge"},
        "driver_requirements": {"recommended", "capabilities", "ios_ax_tree_expected"},
    }[root]:
        return SAFETY
    if ((root == "ios_versions" and (not tail or (len(tail) == 1 and type(tail[0]) is int))) or
            (root == "schema_version" and not tail) or
            (root == "driver_requirements" and len(tail) == 2 and tail[0] == "capabilities"
             and type(tail[1]) is int)):
        return SAFETY
    if root == "parameters" and tail and isinstance(tail[0], str):
        name, *field = tail
        if field == ["description"]:
            return STANDARD
        if (not field or field == ["type"] or field == ["default"] or
                (len(field) == 2 and field[0] == "default" and type(field[1]) is int)):
            return SAFETY if name in used_parameters else STANDARD
    if root == "steps" and tail and isinstance(tail[0], str):
        field = tail[1:]
        if not field and op in {"add", "remove"}:
            return SAFETY  # Changing the set of executable steps affects the plan.
        if field in (["title"], ["notes"]):
            return STANDARD
        if len(field) == 1 and field[0] in {"phase", "risk", "requires_confirmation", "action",
                                            "parameter_ref", "on_mismatch", "rollback"}:
            return SAFETY
        if len(field) == 2 and field[0] in {"target", "expected_state", "verify"} and field[1] in {
            "target": {"surface", "app", "navigation_path", "label_aliases"},
            "expected_state": {"kind", "value"}, "verify": {"method", "assertion"},
        }[field[0]]:
            return SAFETY
        if (len(field) == 3 and field[0] == "target" and field[1] in {"navigation_path", "label_aliases"}
                and type(field[2]) is int):
            return SAFETY
        # The validator permits arbitrary JSON inside step.params; do not infer its meaning.
    return REVIEW


def describe(record, group):
    path = record.get("path")
    if not isinstance(path, list) or not path or not all(type(x) in (int, str) for x in path):
        return "Unrecognized comparison record"
    label = " / ".join(code(x) for x in path)
    op = record.get("op")
    verb = {"replace": "Changed", "order": "Reordered", "remove": "Removed", "add": "Added"}
    text = f"{verb.get(op, 'Review') if isinstance(op, str) else 'Review'} {label}"
    # Show bounded metadata and policy transitions, not free-form prose or payloads.
    if op == "replace" and group != REVIEW and (path in (["id"], ["version"], ["category"]) or
            path[0] == "safety" or
            (len(path) == 3 and path[0] == "steps" and path[-1] in {"risk", "requires_confirmation"})):
        text += f": {code(record['before'])} → {code(record['after'])}"
    return text


def render(before, after, records):
    used = {s["parameter_ref"] for m in (before, after) for s in m["steps"] if "parameter_ref" in s}
    groups = {SAFETY: [], STANDARD: [], REVIEW: []}
    for record in records:
        group = classify(record, used) if isinstance(record, dict) else REVIEW
        groups[group].append(describe(record, group) if isinstance(record, dict) else
                             "Unrecognized comparison record")
    lines = ["# Preset change report", "", f"{code(before['id'])} → {code(after['id'])}", "",
             "Read-only comparison. Neither preset was applied; this report grants no approval."]
    if not any(groups.values()):
        lines += ["", "No changes."]
    for group, items in groups.items():
        if items:
            lines += ["", f"## {group} ({len(items)})"]
            if group == REVIEW:
                lines.append("Check these changes with the user before acting; their impact is unknown.")
            lines.extend("- " + item for item in items)

    lines += ["", "## Required confirmations (candidate)",
              "Before a flagged step, show the step, reason and rollback; wait for explicit approval."]
    gates = [s for s in after["steps"] if s["requires_confirmation"]]
    lines.extend(f"- {code(s['id'])}: requires_confirmation = true (risk: {code(s['risk'])})."
                 for s in gates)
    if not gates:
        lines.append("No candidate step sets requires_confirmation to true.")
    prompts = []
    for step in after["steps"]:
        reasons = []
        if step["action"] in {"ask_user", "manual_step"}:
            reasons.append(f"wait for the user's choice or action ({step['action']})")
        if step["verify"]["method"] == "user_confirmation" or step["expected_state"]["kind"] == "user_confirmed":
            reasons.append("verify with the user")
        if step["on_mismatch"] == "ask_user":
            reasons.append("ask the user if verification fails")
        if reasons:
            prompts.append(f"- {code(step['id'])}: " + "; ".join(reasons) + ".")
    if prompts:
        lines += ["", "## Other user checkpoints (candidate)", *prompts]
    lines += ["", "The preflight plan, stop on authentication, privacy redaction and no-app-deletion "
              "policy still apply. Destructive steps are invalid, not approvable."]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="Original manifest")
    parser.add_argument("after", type=Path, help="Candidate manifest")
    args = parser.parse_args(argv)
    try:
        before = load_manifest(args.before)
        after = load_manifest(args.after)
        report = render(before, after, compare(before, after))
    except (ValueError, OSError, RecursionError) as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 1
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
