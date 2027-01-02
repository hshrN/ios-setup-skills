from __future__ import annotations

from collections import Counter
import re

from redaction_policy import (
    BUNDLE_ID, PROTECTED, SCREENS, SAFE_PARAMETER_NAMES, SAFE_PARAM_VALUES, VERSION,
    Audit, PolicyBlocked, action_shape, audit_preset, known_target, safe_parameter, stop_categories,
)

MUTATIONS = frozenset(("toggle_switch", "select_option", "move_to_app_library"))
MANUAL = frozenset(("ask_user", "manual_step"))
SAFE_OBSERVATIONS = SAFE_PARAM_VALUES | frozenset(("Enabled", "Disabled", "None", "grayscale", "other",
                                                   "Draft reviewed separately", "ON", "OFF"))

class DryRunOnly(RuntimeError):
    pass

class DryRunAdapter:
    bundle_id = BUNDLE_ID

    def bind(self, *args, **kwargs):
        raise DryRunOnly("Dry-run adapter cannot bind a live window.")

    def observe(self, *args, **kwargs):
        raise DryRunOnly("Dry-run adapter cannot capture a live screen.")

    def execute(self, *args, **kwargs):
        raise DryRunOnly("Dry-run adapter cannot dispatch any input.")

    def verify(self, *args, **kwargs):
        raise DryRunOnly("Dry-run adapter cannot verify device state.")

    def rollback(self, *args, **kwargs):
        raise DryRunOnly("No changes were applied; nothing can be rolled back.")

def inspect_stop_screen(value):
    audit = Audit("stop-screen")
    for category in stop_categories(value):
        audit.add("block", "protected-" + category)
    if not isinstance(value, str) or value not in SCREENS:
        audit.add("block", "unrecognized-screen")
    return audit.report()

def public_target(step):
    if not known_target(step):
        return {"surface": step["target"]["surface"], "path_review_locally": True}
    result = {
        "surface": step["target"]["surface"], "app": step["target"]["app"],
        "navigation_path": list(step["target"]["navigation_path"]),
    }
    if step["target"].get("label_aliases"):
        result["label_aliases"] = list(step["target"]["label_aliases"])
    return result

def public_parameters(step):
    if not action_shape(step):
        return {"review_locally": True}
    if step["action"] in MANUAL or step["action"] == "capture_checkpoint":
        return {"review_locally": True}
    return dict(step["params"])

def public_expected(step):
    expected = step["expected_state"]
    kind, value = expected["kind"], expected["value"]
    result = {"kind": kind}
    if kind == "option_selected" and isinstance(value, str) and value in SAFE_PARAM_VALUES:
        result["value"] = value
    elif kind == "toggle_state" and value in (
        "Scheduled Summary = ON", "Scheduled Summary = OFF",
        "Reduce Motion = ON", "Reduce Motion = OFF",
        "Color Filters = ON (Grayscale)", "Color Filters = OFF",
        "Show in App Library = ON", "Show in App Library = OFF",
    ):
        result["value"] = value
    elif kind == "user_confirmed" and (
        value in SAFE_OBSERVATIONS or re.fullmatch(r"(?:[1-9]|1[0-9]|20)", value) or
        all(part in SAFE_OBSERVATIONS for part in value.split(", "))
    ):
        result["value"] = value
    elif kind == "window_visible":
        result["value"] = "One usable, uniquely bound Mirroring window must be confirmed"
    elif kind == "screen_contains" and value in ("Show Previews", "Color Filters", "Newly Downloaded Apps"):
        result["value"] = value
    elif kind == "label_absent_from_home" and step["action"] == "move_to_app_library":
        result["value"] = "Only explicitly approved apps absent from Home Screen; no uninstall"
    else:
        result["value_review_locally"] = True
    return result

def parameter_decision(manifest, step):
    if "parameter_ref" not in step:
        return None, False
    name = step["parameter_ref"]
    spec = manifest["parameters"][name]
    value = safe_parameter(name, spec)
    if name not in SAFE_PARAMETER_NAMES or value is None:
        return {"review_locally": True}, True
    decision = {"name": name, "type": spec["type"], "default": value}
    action = step["action"]
    mismatch = False
    if action == "select_option":
        mismatch = value != step["params"].get("option")
    elif action == "toggle_switch":
        mismatch = type(value) is not bool or ("on" if value else "off") != step["params"].get("state")
    elif action == "move_to_app_library":
        mismatch = not isinstance(value, list)
    return decision, mismatch

def coherent_postcondition(step):
    params = step["params"]
    expected = step["expected_state"]
    if step["action"] == "select_option":
        return expected["kind"] == "option_selected" and expected["value"] == params.get("option")
    if step["action"] == "toggle_switch":
        label = step["target"]["navigation_path"][-1] if step["target"]["navigation_path"] else ""
        if label == "Grayscale":
            desired = "Color Filters = ON (Grayscale)"
        else:
            desired = label + " = " + str(params.get("state", "")).upper()
        return expected["kind"] == "toggle_state" and expected["value"] == desired
    if step["action"] == "move_to_app_library":
        return expected["kind"] == "label_absent_from_home"
    return True

def build_plan(data, expected_id=None):
    audit = audit_preset(data, expected_id)
    if audit["status"] == "block":
        raise PolicyBlocked(audit)
    rows = []
    counters = Counter()
    for index, step in enumerate(data["steps"], 1):
        action = step["action"]
        target_ok = known_target(step)
        recognized = action_shape(step)
        parameter, conflict = parameter_decision(data, step)
        postcondition_ok = coherent_postcondition(step) if recognized else False
        manual_review = not target_ok or not recognized or conflict or not postcondition_ok
        confirmation = bool(step["requires_confirmation"] or action in MUTATIONS or action in MANUAL or manual_review)
        if manual_review:
            disposition = "blocked_pending_review"
        elif action in MANUAL:
            disposition = "manual_handoff"
        elif action in MUTATIONS:
            disposition = "confirmation_before_change"
        elif confirmation:
            disposition = "confirmation_before_check"
        else:
            disposition = "read_only_check"
        counters[disposition] += 1
        row = {
            "ordinal": index,
            "phase": step["phase"],
            "risk": step["risk"],
            "action": action,
            "target": public_target(step),
            "action_parameters": public_parameters(step),
            "expected_state": public_expected(step),
            "verification_method": step["verify"]["method"],
            "mismatch_rule": step["on_mismatch"],
            "disposition": disposition,
            "explicit_confirmation_required": confirmation,
            "source_confirmation_required": step["requires_confirmation"],
            "checkpoints": [
                "confirm_exact_window",
                "fresh_screen_check_stop_if_protected_unknown_locked_or_paused",
                "confirm_before_action_if_required",
                "fresh_redacted_postcondition_check",
            ],
            "prior_state": "not_observed",
            "rollback": "record_prior_state_and_review_verified_change_in_reverse_order" if action in MUTATIONS else
                        "no_mutation_or_rollback_planned",
            "outcome": "not_executed",
        }
        if action in MUTATIONS:
            row["checkpoints"].insert(2, "record_actual_prior_value_stop_if_unknown_or_already_matching")
        if action == "move_to_app_library":
            row["checkpoints"].insert(3, "confirm_exact_local_app_list_never_delete_app")
        if parameter is not None:
            row["resolved_parameter"] = parameter
        if manual_review:
            row["review_reasons"] = [
                label for condition, label in (
                    (not target_ok, "unrecognized_target"), (not recognized, "unrecognized_action"),
                    (conflict, "parameter_conflict_or_unprojected_value"),
                    (not postcondition_ok, "postcondition_requires_review"),
                ) if condition
            ]
        if action in MANUAL:
            row["manual_instruction"] = "Read the original step locally; ask for a specific user choice without requesting credentials."
        rows.append(row)
    return {
        "plan_version": 1,
        "execution": "dry_run_only_no_device_changes",
        "source_category": data["category"],
        "source_version": data["version"] if re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", data["version"]) else "review-locally",
        "ios_versions": sorted(version for version in data["ios_versions"] if VERSION.fullmatch(version)),
        "adapter": {
            "bundle_id": BUNDLE_ID,
            "target": "single_iPhone_Mirroring_window",
            "capabilities_required": sorted(data["driver_requirements"]["capabilities"]),
            "ios_ax_tree_expected": False,
            "live_binding": False,
            "input_dispatch": False,
            "image_capture": False,
            "preflight": [
                "review_entire_ordered_plan_with_user",
                "resolve_defaults_without_parameter_substitution",
                "check_single_window_and_current_screen_before_any_future_action",
                "pause_for_auth_or_unknown_screen_never_enter_credentials",
            ],
            "hard_stop_categories": sorted(PROTECTED),
        },
        "safety": {
            "allow_app_deletion": False,
            "requires_preflight_plan": True,
            "stop_on_auth_prompt": True,
            "privacy_redacted": True,
            "default_app_cleanup": data["safety"]["default_app_cleanup"],
            "rollback_requires_verified_prior_state": True,
        },
        "privacy_audit": audit,
        "summary": {
            "steps": len(rows),
            "explicit_confirmation_required": sum(row["explicit_confirmation_required"] for row in rows),
            "read_only_checks": counters["read_only_check"],
            "manual_handoffs": counters["manual_handoff"],
            "blocked_pending_review": counters["blocked_pending_review"],
            "proposed_mutations": sum(row["action"] in MUTATIONS for row in rows),
            "executed": 0,
            "verified": 0,
        },
        "steps": rows,
    }

def render_plan(plan):
    lines = ["# Offline iPhone setup plan", "",
             "Dry run only. No device actions performed or verified; no permission to apply.", "",
             "Target: " + plan["adapter"]["bundle_id"], "",
             f"{plan['summary']['steps']} steps; {plan['summary']['explicit_confirmation_required']} confirmation gates.", "",
             "Every step must check the exact window and protected screens. Record actual prior values before any future mutation.", ""]
    for row in plan["steps"]:
        path = " → ".join(row["target"].get("navigation_path", [])) or "Review target locally"
        lines += [f"## {row['ordinal']}. {row['action']}", "",
                  f"- Target: {path}",
                  f"- Disposition: {row['disposition']}",
                  f"- Explicit confirmation: {'yes' if row['explicit_confirmation_required'] else 'no'}",
                  f"- Expected: {row['expected_state'].get('value', 'Review original postcondition locally')}",
                  f"- Verification: {row['verification_method']}; mismatch: {row['mismatch_rule']}",
                  f"- Rollback: {row['rollback']}",
                  "- Outcome: not executed",
                  "- Checkpoints: " + " → ".join(row["checkpoints"]),
                  "- Action parameters: " + str(row["action_parameters"]), ""]
        if "resolved_parameter" in row:
            lines += ["- Resolved parameter: " + str(row["resolved_parameter"]), ""]
        if "review_reasons" in row:
            lines += ["- Review reasons: " + ", ".join(row["review_reasons"]), ""]
    return "\n".join(lines).rstrip() + "\n"
