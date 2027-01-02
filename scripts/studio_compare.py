from __future__ import annotations

from collections import Counter
from itertools import combinations

from studio_manifest import StudioError, canonical_json, digest, json_equal, pointer, require_manifest


def identity(manifest):
    return {"id": manifest["id"], "version": manifest["version"],
            "sha256": digest(canonical_json(manifest)), "title": manifest["title"]}


def confirmations(manifest):
    result = []
    for step in manifest["steps"]:
        reasons = []
        if step["requires_confirmation"]:
            reasons.append("requires_confirmation")
        if step["risk"] in ("requires_confirmation", "destructive"):
            reasons.append("risk:" + step["risk"])
        if step["action"] == "ask_user":
            reasons.append("ask_user")
        if reasons:
            result.append({"step_id": step["id"], "title": step["title"], "reasons": reasons,
                           "rollback": step["rollback"]})
    return result


def manual_steps(manifest):
    return [step["id"] for step in manifest["steps"] if step["action"] in ("manual_step", "ask_user")]


def record(parts, kind, before=None, after=None):
    item = {"path": pointer(parts), "change": kind}
    if kind != "add":
        item["before"] = before
    if kind != "remove":
        item["after"] = after
    return item


def field_diff(before, after, parts=()):
    if json_equal(before, after):
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        changes = []
        for key in sorted(before.keys() | after.keys()):
            if key not in before:
                changes.append(record(parts + (key,), "add", after=after[key]))
            elif key not in after:
                changes.append(record(parts + (key,), "remove", before=before[key]))
            else:
                changes.extend(field_diff(before[key], after[key], parts + (key,)))
        return changes
    return [record(parts, "replace", before, after)]


def path_parts(path):
    return [item.replace("~1", "/").replace("~0", "~") for item in path[1:].split("/")]


def affected_gates(change, left, right):
    parts = path_parts(change["path"])
    root = parts[0]
    gates = {entry["step_id"] for manifest in (left, right) for entry in confirmations(manifest)}
    if root == "steps":
        if len(parts) >= 2 and parts[1] not in ("@order", ""):
            return sorted({parts[1]} & gates)
        return sorted(gates)
    if root == "parameters" and len(parts) >= 2:
        used = {step["id"] for manifest in (left, right) for step in manifest["steps"]
                if step.get("parameter_ref") == parts[1]}
        return sorted(used & gates)
    if root in ("platform", "safety", "driver_requirements", "schema_version", "ios_versions"):
        return sorted(gates)
    return []


def classify(change, left, right):
    parts = path_parts(change["path"])
    root = parts[0]
    if root in ("id", "title", "author", "version", "summary", "category", "tags"):
        group, classification = "metadata", "standard"
    elif root in ("safety", "platform", "driver_requirements", "schema_version", "ios_versions"):
        group, classification = "safety", "safety-affecting"
    elif root == "steps":
        group = "steps"
        classification = "standard" if len(parts) == 3 and parts[2] in ("title", "notes") else "safety-affecting"
    elif root == "parameters":
        group = "parameters"
        classification = "standard" if len(parts) == 3 and parts[2] == "description" else "safety-affecting"
    else:
        group, classification = "other", "manual-review"
    return {**change, "group": group, "classification": classification,
            "affected_confirmation_ids": affected_gates(change, left, right)}


def compare(left, right):
    return confirmed_compare(require_manifest(left), require_manifest(right))


def confirmed_compare(left, right):
    left_meta = {key: value for key, value in left.items() if key != "steps"}
    right_meta = {key: value for key, value in right.items() if key != "steps"}
    changes = field_diff(left_meta, right_meta)
    before = {step["id"]: step for step in left["steps"]}
    after = {step["id"]: step for step in right["steps"]}
    before_order = list(before)
    after_order = list(after)

    for step_id in sorted(before.keys() | after.keys()):
        if step_id not in before:
            changes.append(record(("steps", step_id), "add", after=after[step_id]))
        elif step_id not in after:
            changes.append(record(("steps", step_id), "remove", before=before[step_id]))
        else:
            changes.extend(field_diff(before[step_id], after[step_id], ("steps", step_id)))
    if before_order != after_order:
        changes.append(record(("steps", "@order"), "replace", before_order, after_order))

    classified = [classify(change, left, right) for change in changes]
    counts = Counter(change["classification"] for change in classified)
    return {"format_version": 1, "before": identity(left), "after": identity(right),
            "changes": classified,
            "summary": {"total": len(classified), "standard": counts["standard"],
                        "safety_affecting": counts["safety-affecting"], "manual_review": counts["manual-review"]},
            "before_confirmations": confirmations(left), "after_confirmations": confirmations(right),
            "after_manual_steps": manual_steps(right),
            "execution": "review_only_no_changes_applied"}


def markdown_value(value):
    import re
    text = canonical_json(value).decode("utf-8").strip().replace("\n", " ")
    text = text.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    fence = "\u0060" * (1 + max((len(run) for run in re.findall(r"\u0060+", text)), default=0))
    return fence + " " + text + " " + fence


def render_diff(report):
    summary = report["summary"]
    lines = ["# Preset Studio change report", "",
             "Review only. This file does not authorize or apply any setting change.", "",
             "Before: " + markdown_value(report["before"]), "After: " + markdown_value(report["after"]), "",
             f"Changes: {summary['total']} · safety-affecting: {summary['safety_affecting']} "
             f"· standard: {summary['standard']} · manual review: {summary['manual_review']}", ""]
    for classification in ("safety-affecting", "standard", "manual-review"):
        lines.append("## " + classification.capitalize())
        selected = [item for item in report["changes"] if item["classification"] == classification]
        if not selected:
            lines.append("None.")
        for change in selected:
            lines.append(f"- {markdown_value(change['path'])} ({change['change']})")
            for key in ("before", "after"):
                if key in change:
                    lines.append(f"  - {key.capitalize()}: {markdown_value(change[key])}")
            if change["affected_confirmation_ids"]:
                lines.append("  - Re-review confirmation gates: " + markdown_value(change["affected_confirmation_ids"]))
        lines.append("")
    for key, title in (("before_confirmations", "Original confirmation gates"), ("after_confirmations", "Target confirmation gates")):
        lines.extend([f"## {title}", ""])
        for entry in report[key]:
            lines.append("- " + markdown_value(entry))
        if not report[key]:
            lines.append("None declared; the execution workflow's preflight, hard stops and human approval still apply.")
        lines.append("")
    lines.extend(["## Target manual/user steps", "",
                  markdown_value(report["after_manual_steps"]),
                  "", "All actual confirmations must be obtained during the separate reviewed execution workflow.", ""])
    return "\n".join(lines)


def audit(manifests):
    if len(manifests) < 1 or len(manifests) > 100:
        raise StudioError("Select 1 to 100 manifests")
    validated = sorted((require_manifest(manifest) for manifest in manifests),
                       key=lambda m: (m["id"], m["version"], digest(canonical_json(m))))
    records = []
    for left, right in combinations(validated, 2):
        report = confirmed_compare(left, right)
        records.append({"before": report["before"], "after": report["after"], "summary": report["summary"],
                        "before_confirmations": report["before_confirmations"],
                        "after_confirmations": report["after_confirmations"]})
    totals = {key: sum(pair["summary"][key] for pair in records)
              for key in ("total", "standard", "safety_affecting", "manual_review")}
    return {"format_version": 1, "presets": [identity(m) for m in validated], "pairs": records,
            "summary": {"preset_count": len(validated), "pair_count": len(records), **totals},
            "execution": "review_only_no_changes_applied"}


def render_audit(report):
    lines = ["# Preset Studio pairwise audit", "",
             "Offline review only. No presets were applied.", "",
             "Summary: " + markdown_value(report["summary"]), "", "## Presets"]
    lines += ["- " + markdown_value(preset) for preset in report["presets"]]
    lines += ["", "## Pairwise differences"]
    for pair in report["pairs"]:
        lines.extend(["- " + markdown_value(pair["before"]["id"]) + " → " + markdown_value(pair["after"]["id"]),
                      "  - Counts: " + markdown_value(pair["summary"]),
                      "  - Original confirmation steps: " + markdown_value([x["step_id"] for x in pair["before_confirmations"]]),
                      "  - Target confirmation steps: " + markdown_value([x["step_id"] for x in pair["after_confirmations"]])])
    if not report["pairs"]:
        lines.append("No pairs (one selected preset).")
    lines.extend(["", "Confirmation lists are review reminders, never authorization to execute.", ""])
    return "\n".join(lines)
