from __future__ import annotations

from collections import Counter
import json

from execution_plan import build_plan
from studio_manifest import canonical_json

def diff_manifests(before, after, *, before_id=None, after_id=None):
    left = build_plan(before, before_id)
    right = build_plan(after, after_id)
    changes = []

    def change(path, old, new, kind):
        safety = not path or path[0] not in ("source_category", "source_version")
        item = {"field": "/".join(map(str, path)), "kind": kind,
                "classification": "safety-affecting" if safety else "metadata"}
        if kind != "added":
            item["before"] = old
        if kind != "removed":
            item["after"] = new
        changes.append(item)

    def walk(path, old, new):
        if canonical_json(old) == canonical_json(new):
            return
        if isinstance(old, dict) and isinstance(new, dict):
            for key in sorted(old.keys() | new.keys()):
                if key not in old:
                    change(path + (key,), None, new[key], "added")
                elif key not in new:
                    change(path + (key,), old[key], None, "removed")
                else:
                    walk(path + (key,), old[key], new[key])
        elif path == ("steps",) and isinstance(old, list) and isinstance(new, list):
            for i in range(max(len(old), len(new))):
                if i >= len(old):
                    change(path + (i + 1,), None, new[i], "added")
                elif i >= len(new):
                    change(path + (i + 1,), old[i], None, "removed")
                else:
                    walk(path + (i + 1,), old[i], new[i])
        else:
            change(path, old, new, "changed")

    walk((), left, right)
    unprojected = []
    for key in sorted(before.keys() | after.keys()):
        if key not in before or key not in after or canonical_json(before[key]) != canonical_json(after[key]):
            unprojected.append(key)
    if unprojected and not changes:
        changes.append({"field": "local-source-review", "kind": "changed",
                        "classification": "safety-affecting", "note": "Source changed outside safe plan projection; review the originals locally."})
    stats = Counter(item["classification"] for item in changes)
    return {
        "diff_version": 1,
        "execution": "dry_run_only_no_device_changes",
        "summary": {"total": len(changes), "safety_affecting": stats["safety-affecting"],
                    "metadata": stats["metadata"]},
        "source_sections_changed": unprojected,
        "local_source_review_required": bool(unprojected),
        "before_confirmation_count": left["summary"]["explicit_confirmation_required"],
        "after_confirmation_count": right["summary"]["explicit_confirmation_required"],
        "changes": changes,
    }

def render_diff(report):
    lines = ["# Offline plan comparison", "",
             "No preset was applied. A removed gate is not permission to act.", "",
             f"Changes: {report['summary']['total']} ({report['summary']['safety_affecting']} safety-affecting).", "",
             f"Confirmation counts: {report['before_confirmation_count']} → {report['after_confirmation_count']}.", ""]
    if report["source_sections_changed"]:
        lines += ["Review original local sections: " + ", ".join(report["source_sections_changed"]) + ".", ""]
    for item in report["changes"]:
        lines += [f"## {item['field']} — {item['classification']}", "",
                  item["kind"], ""]
        for key in ("before", "after"):
            if key in item:
                lines += [f"{key.title()}: `{json.dumps(item[key], ensure_ascii=True, sort_keys=True)}`", ""]
        if "note" in item:
            lines += [item["note"], ""]
    if not report["changes"]:
        lines += ["No changes.", ""]
    return "\n".join(lines).rstrip() + "\n"
