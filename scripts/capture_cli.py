from __future__ import annotations

import argparse
import base64
import hashlib
import html
import sys
from pathlib import Path

from capture_ingest import DRAFT_ID, ingest_capture
from execution_plan import build_plan, render_plan
from plan_diff import diff_manifests, render_diff
from redaction_policy import Audit, PolicyBlocked, audit_preset, inspect_capture, read_input
from studio_manifest import StudioError, atomic_output, canonical_json

CSS = """body{font:1rem/1.6 system-ui,sans-serif;color:#172942;background:#f6f8fc;margin:0}
main{max-width:76rem;margin:auto;padding:2rem}h1,h2{line-height:1.2}header{background:#162f4a;color:#fff;border-radius:1rem;padding:1.8rem}
.badge{display:inline-block;background:#dceafa;color:#162f4a;border-radius:.4rem;padding:.2rem .6rem;font-weight:700}
section{margin:1.5rem 0;background:white;border:1px solid #d7e0ed;border-radius:1rem;padding:1.3rem}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(10rem,1fr));gap:1rem;list-style:none;padding:0}
.cards li{background:#eef3f9;padding:1rem;border-radius:.5rem}strong{color:#162f4a}
.table-wrap{overflow:auto}table{border-collapse:collapse;width:100%}caption{text-align:left;font-weight:600}
th,td{text-align:left;vertical-align:top;padding:.8rem;border-bottom:1px solid #d7e0ed}th{background:#eaf0f8}
td{overflow-wrap:anywhere;white-space:pre-line}.muted{color:#4b607a}.warning{border-left:5px solid #8c4d00;padding-left:.8rem}
@media(max-width:42rem){main{padding:.8rem}header,section{padding:1rem}th,td{min-width:7rem}}"""

class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "error: invalid capture-planner arguments; use --help.\n")

def make_preview(plan):
    def escape(value):
        return html.escape(str(value), quote=True)
    style_hash = base64.b64encode(hashlib.sha256(CSS.encode("utf-8")).digest()).decode("ascii")
    csp = "default-src 'none'; script-src 'none'; style-src 'sha256-" + style_hash + "'; img-src 'none'; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    summary = plan["summary"]
    cards = "".join(f"<li><strong>{escape(value)}</strong><br>{escape(label)}</li>" for label, value in (
        ("Plan steps", summary["steps"]), ("Confirmation gates", summary["explicit_confirmation_required"]),
        ("Manual handoffs", summary["manual_handoffs"]), ("Proposed mutations", summary["proposed_mutations"]),
        ("Blocked review steps", summary["blocked_pending_review"]), ("Device actions executed", summary["executed"]),
    ))
    rows = []
    for row in plan["steps"]:
        target = " → ".join(row["target"].get("navigation_path", [])) or "Review target locally"
        expected = row["expected_state"].get("value", "Review original postcondition locally")
        columns = (row["ordinal"], row["phase"], row["action"] + "\n" + str(row["action_parameters"]), target,
                   expected + "\n" + row["verification_method"] + " · mismatch: " + row["mismatch_rule"],
                   row["disposition"], "Required" if row["explicit_confirmation_required"] else "Not required for this check")
        checkpoints = "<ul>" + "".join("<li>" + escape(value) + "</li>" for value in row["checkpoints"]) + "</ul>"
        local_review = "<p>" + escape(", ".join(row.get("review_reasons", []))) + "</p>" if row.get("review_reasons") else ""
        params = "<p>" + escape(str(row["resolved_parameter"])) + "</p>" if "resolved_parameter" in row else ""
        rows.append("<tr>" + "".join("<td>" + escape(value) + "</td>" for value in columns) +
                    "<td>" + checkpoints + local_review + params + "</td><td>" + escape(row["rollback"]) +
                    "</td><td>Not executed</td></tr>")
    stops = "".join("<li>" + escape(value) + "</li>" for value in plan["adapter"]["hard_stop_categories"])
    findings = "".join("<li>" + escape(item["severity"] + " · " + item["category"] + " × " + str(item["count"])) + "</li>"
                       for item in plan["privacy_audit"]["findings"])
    if not findings:
        findings = "<li>No policy findings; review the original local draft separately before sharing.</li>"
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="' + escape(csp) + '">'
        '<title>Offline iPhone setup plan</title><style>' + CSS + '</style></head><body><main>'
        '<header><span class="badge">DRY RUN · NO DEVICE CHANGES</span>'
        '<h1>Capture planner</h1><p>Review the ordered plan and its safety gates. No action, device state, or delivery has been verified.</p></header>'
        '<section aria-labelledby="overview"><h2 id="overview">Plan at a glance</h2><ul class="cards">' + cards + '</ul>'
        '<p class="warning">Never delete apps. Confirm the exact Mirroring window and stop on protected, unknown, locked, or paused screens. '
        'Only a separate reviewed process may act. Restore only a verified previous value; there is nothing to roll back in this dry run.</p></section>'
        '<section><h2>Ordered review</h2><div class="table-wrap" role="region" aria-label="Scrollable review table" tabindex="0"><table>'
        '<caption>Proposed checks and changes (not executed)</caption><thead><tr>' +
        "".join("<th scope=\"col\">" + label + "</th>" for label in
                ("Step", "Phase", "Action and parameters", "Target", "Expected / verify", "Disposition", "Confirmation", "Checkpoints / review", "Rollback policy", "Outcome")) +
        '</tr></thead><tbody>' + "".join(rows) + '</tbody></table></div></section>'
        '<section><h2>Hard stops</h2><p>Adapter target: ' + escape(plan["adapter"]["bundle_id"]) +
        '. No binding, screenshots, or input dispatch are implemented.</p><ul>' + stops + '</ul></section>'
        '<section><h2>Privacy audit</h2><p>Result: ' + escape(plan["privacy_audit"]["status"]) +
        '. The audit reports categories and counts only; no raw screenshots or unprojected text are included.</p><ul>' +
        findings + '</ul></section>'
        '<section><h2>Evidence and limitations</h2><p>Offline synthetic or local-manifest data only. '
        'This report does not verify an iPhone, setting, current screen, or user authorization.</p></section>'
        '</main></body></html>\n'
    ).encode("utf-8")

def preset_input(value):
    path = Path(value)
    return read_input(path, "preset"), path.parent.name if path.name == "setup.json" else None

def report_output(report, fmt="json"):
    if fmt == "json":
        sys.stdout.write(canonical_json(report).decode("utf-8"))
    else:
        print("# Privacy audit")
        print("")
        print("Status: " + report["status"])
        for key, count in report["counts"].items():
            print(f"- {key}: {count}")
        for finding in report["findings"]:
            print(f"- {finding['severity']}: {finding['category']} ({finding['count']})")
        print("\nNo device operations performed.")

def write_output(path, data, sources):
    path = Path(path)
    repo = Path(__file__).resolve().parent.parent
    if repo == path.resolve() or repo in path.resolve().parents:
        raise StudioError("Choose a scratch output outside the repository.")
    atomic_output(path, data, inputs=[Path(source) for source in sources], force=False)

def parser():
    root = SafeParser(description="Offline capture audit, draft ingestion, and iPhone setup plan review.")
    sub = root.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("ingest", help="Create a validated abstract draft (no device actions).")
    ingest.add_argument("--capture", required=True)
    ingest.add_argument("--out", required=True, help="New captured-setup/setup.json outside the checkout")
    audit = sub.add_parser("audit")
    group = audit.add_mutually_exclusive_group(required=True)
    group.add_argument("--capture")
    group.add_argument("--preset")
    audit.add_argument("--format", choices=("json", "markdown"), default="json")
    plan = sub.add_parser("plan")
    plan.add_argument("--preset", required=True)
    plan.add_argument("--format", choices=("json", "markdown"), default="json")
    diff = sub.add_parser("diff")
    diff.add_argument("--before", required=True)
    diff.add_argument("--after", required=True)
    diff.add_argument("--format", choices=("json", "markdown"), default="json")
    preview = sub.add_parser("preview")
    preview.add_argument("--preset", required=True)
    preview.add_argument("--html-out", required=True)
    return root

def run(args):
    if args.command == "audit":
        if args.capture is not None:
            report, _ = inspect_capture(read_input(args.capture, "capture"))
        else:
            preset, expected = preset_input(args.preset)
            report = audit_preset(preset, expected)
        report_output(report, args.format)
        return 2 if report["status"] == "block" else 0
    if args.command == "ingest":
        capture = read_input(args.capture, "capture")
        draft, report = ingest_capture(capture)
        output = Path(args.out)
        if output.name != "setup.json" or output.parent.name != DRAFT_ID or output.parent.resolve().name != DRAFT_ID:
            raise StudioError("Choose a new captured-setup/setup.json output.")
        write_output(output, canonical_json(draft), [args.capture])
        report_output(report)
        return 0
    if args.command == "diff":
        before, before_id = preset_input(args.before)
        after, after_id = preset_input(args.after)
        diff = diff_manifests(before, after, before_id=before_id, after_id=after_id)
        sys.stdout.write(render_diff(diff) if args.format == "markdown" else canonical_json(diff).decode("utf-8"))
        return 0
    preset, expected = preset_input(args.preset)
    plan = build_plan(preset, expected)
    if args.command == "plan":
        sys.stdout.write(render_plan(plan) if args.format == "markdown" else canonical_json(plan).decode("utf-8"))
    else:
        write_output(args.html_out, make_preview(plan), [args.preset])
        sys.stdout.write(canonical_json({"status": "preview_written", "execution": plan["execution"],
                                         "steps": plan["summary"]["steps"]}).decode("utf-8"))
    return 0

def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return run(args)
    except PolicyBlocked as exc:
        report_output(exc.report, getattr(args, "format", "json") if args.command == "audit" else "json")
        return 2
    except (OSError, StudioError, ValueError, TypeError, KeyError, RecursionError, UnicodeError):
        audit = Audit("capture-planner")
        audit.add("block", "input-or-output-rejected")
        report_output(audit.report())
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
