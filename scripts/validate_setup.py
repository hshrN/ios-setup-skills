#!/usr/bin/env python3
"""Zero-dependency validator for ios-setup-skills manifests (Python 3.9+)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
PRESETS_DIR = ROOT / "presets"

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
TAG_RE = re.compile(r"^[a-z0-9-]+$")

VALID_CATEGORIES = {
    "minimal",
    "digital-health",
    "notifications",
    "focus",
    "privacy",
    "custom",
}
VALID_CLEANUP = {"remove-from-home-screen", "keep-in-folders", "none"}
VALID_CAPABILITIES = {
    "window_targeting",
    "screenshot",
    "ocr_or_vision",
    "pointer_click",
    "pointer_long_press",
    "pointer_scroll",
    "keyboard_shortcut",
    "text_input",
}
VALID_PARAM_TYPES = {"string", "boolean", "integer", "string_list"}
VALID_PHASES = {
    "preflight",
    "settings",
    "home_screen",
    "notifications",
    "focus",
    "display",
    "app_cleanup",
    "verify",
}
VALID_RISKS = {"read_only", "reversible", "requires_confirmation", "destructive"}
VALID_SURFACES = {"host_macos", "ios_mirror"}
VALID_ACTIONS = {
    "verify_window",
    "shortcut",
    "open_spotlight",
    "tap_label",
    "toggle_switch",
    "long_press_label",
    "move_to_app_library",
    "select_option",
    "scroll_find",
    "capture_checkpoint",
    "ask_user",
    "manual_step",
}
VALID_EXPECTED_KINDS = {
    "window_visible",
    "screen_contains",
    "toggle_state",
    "option_selected",
    "label_absent_from_home",
    "checkpoint_saved",
    "user_confirmed",
}
VALID_VERIFY_METHODS = {
    "window_check",
    "screenshot_ocr",
    "screenshot_visual",
    "user_confirmation",
}
VALID_ON_MISMATCH = {"retry_once", "skip_and_log", "ask_user", "abort"}

REQUIRED_TOP_KEYS = {
    "schema_version",
    "id",
    "title",
    "version",
    "category",
    "platform",
    "ios_versions",
    "summary",
    "safety",
    "driver_requirements",
    "parameters",
    "steps",
}
ALLOWED_TOP_KEYS = REQUIRED_TOP_KEYS | {"author", "tags"}

REQUIRED_STEP_KEYS = {
    "id",
    "title",
    "phase",
    "risk",
    "requires_confirmation",
    "target",
    "action",
    "params",
    "expected_state",
    "verify",
    "on_mismatch",
    "rollback",
}
ALLOWED_STEP_KEYS = REQUIRED_STEP_KEYS | {"parameter_ref", "notes"}

FORBIDDEN_NAV_TERMS = (
    "face id",
    "passcode",
    "apple account",
    "apple id",
    "icloud",
    "wallet",
    "apple pay",
    "find my",
    "erase all content",
    "transfer or reset",
    "delete esim",
    "mdm",
    "vpn & device management",
    "passwords",
    "delete app",
)

ACTION_CAPABILITY_MAP = {
    "verify_window": "window_targeting",
    "shortcut": "keyboard_shortcut",
    "open_spotlight": "keyboard_shortcut",
    "tap_label": "pointer_click",
    "toggle_switch": "pointer_click",
    "long_press_label": "pointer_long_press",
    "move_to_app_library": "pointer_long_press",
    "select_option": "pointer_click",
    "scroll_find": "pointer_scroll",
}


def _is_enum_member(value: Any, choices: set[str]) -> bool:
    return isinstance(value, str) and value in choices


def _check_param_default(name: str, param_type: str, default: Any, errors: List[str]) -> None:
    if param_type == "string" and not isinstance(default, str):
        errors.append(f"parameters.{name}.default must be a string")
    elif param_type == "boolean" and not isinstance(default, bool):
        errors.append(f"parameters.{name}.default must be a boolean")
    elif param_type == "integer" and (not isinstance(default, int) or isinstance(default, bool)):
        errors.append(f"parameters.{name}.default must be an integer")
    elif param_type == "string_list":
        if not isinstance(default, list) or not all(isinstance(x, str) for x in default):
            errors.append(f"parameters.{name}.default must be a list of strings")


def validate_manifest(data: Any, source_path: Path | None = None) -> List[str]:
    """Return a list of validation errors; empty list means valid."""
    errors: List[str] = []
    if not isinstance(data, dict):
        return ["Manifest root must be a JSON object"]

    missing = sorted(REQUIRED_TOP_KEYS - set(data.keys()))
    extra = sorted(set(data.keys()) - ALLOWED_TOP_KEYS)
    if missing:
        errors.append(f"Missing required top-level keys: {', '.join(missing)}")
    if extra:
        errors.append(f"Unexpected top-level keys: {', '.join(extra)}")

    if data.get("schema_version") != "1.0":
        errors.append("schema_version must equal '1.0'")

    preset_id = data.get("id")
    if not isinstance(preset_id, str) or not SLUG_RE.match(preset_id):
        errors.append("id must be lowercase kebab-case")
    elif source_path is not None and source_path.name == "setup.json":
        parent_name = source_path.resolve().parent.name
        if parent_name != preset_id:
            errors.append(
                f"Preset folder '{parent_name}' does not match manifest id '{preset_id}'"
            )

    title = data.get("title")
    if not isinstance(title, str) or not (3 <= len(title) <= 80):
        errors.append("title must be a string between 3 and 80 characters")

    version = data.get("version")
    if not isinstance(version, str) or not SEMVER_RE.match(version):
        errors.append("version must be semver (e.g. 0.1.0)")

    if not _is_enum_member(data.get("category"), VALID_CATEGORIES):
        errors.append(f"category must be one of {sorted(VALID_CATEGORIES)}")

    summary = data.get("summary")
    if not isinstance(summary, str) or not (10 <= len(summary) <= 300):
        errors.append("summary must be a string between 10 and 300 characters")

    ios_versions = data.get("ios_versions")
    if (
        not isinstance(ios_versions, list)
        or not ios_versions
        or not all(isinstance(v, str) and len(v) >= 2 for v in ios_versions)
    ):
        errors.append("ios_versions must be a non-empty list of strings")

    if "author" in data and (not isinstance(data["author"], str) or not data["author"].strip()):
        errors.append("author must be a non-empty string")

    if "tags" in data:
        tags = data["tags"]
        if not isinstance(tags, list) or not all(
            isinstance(t, str) and TAG_RE.match(t) for t in tags
        ):
            errors.append("tags must be a list of lowercase kebab-case strings")

    platform = data.get("platform")
    if not isinstance(platform, dict):
        errors.append("platform must be an object")
    else:
        if set(platform.keys()) != {"target_os", "host_os", "bridge"}:
            errors.append("platform must contain only target_os, host_os, bridge")
        if platform.get("target_os") != "ios":
            errors.append("platform.target_os must be 'ios'")
        if platform.get("host_os") != "macos":
            errors.append("platform.host_os must be 'macos'")
        if platform.get("bridge") != "iphone-mirroring":
            errors.append("platform.bridge must be 'iphone-mirroring'")

    safety = data.get("safety")
    if not isinstance(safety, dict):
        errors.append("safety must be an object")
    else:
        expected_safety_keys = {
            "allow_app_deletion",
            "default_app_cleanup",
            "requires_preflight_plan",
            "stop_on_auth_prompt",
            "privacy_redacted",
        }
        if set(safety.keys()) != expected_safety_keys:
            errors.append(f"safety must contain exactly {sorted(expected_safety_keys)}")
        if safety.get("allow_app_deletion") is not False:
            errors.append("safety.allow_app_deletion must be false")
        if not _is_enum_member(safety.get("default_app_cleanup"), VALID_CLEANUP):
            errors.append(f"safety.default_app_cleanup must be one of {sorted(VALID_CLEANUP)}")
        if safety.get("requires_preflight_plan") is not True:
            errors.append("safety.requires_preflight_plan must be true")
        if safety.get("stop_on_auth_prompt") is not True:
            errors.append("safety.stop_on_auth_prompt must be true")
        if safety.get("privacy_redacted") is not True:
            errors.append("safety.privacy_redacted must be true")

    driver = data.get("driver_requirements")
    capabilities: set[str] = set()
    if not isinstance(driver, dict):
        errors.append("driver_requirements must be an object")
    else:
        if set(driver.keys()) != {"recommended", "capabilities", "ios_ax_tree_expected"}:
            errors.append(
                "driver_requirements must contain only recommended, capabilities, ios_ax_tree_expected"
            )
        if not isinstance(driver.get("recommended"), str) or not driver["recommended"].strip():
            errors.append("driver_requirements.recommended must be a non-empty string")
        caps = driver.get("capabilities")
        if not isinstance(caps, list) or not caps:
            errors.append("driver_requirements.capabilities must be a non-empty list")
        else:
            names = [c for c in caps if isinstance(c, str)]
            capabilities = set(names)
            if len(names) != len(capabilities):
                errors.append("driver_requirements.capabilities must not contain duplicates")
            bad = [c for c in caps if not _is_enum_member(c, VALID_CAPABILITIES)]
            if bad:
                errors.append(f"Invalid driver capabilities: {', '.join(map(str, bad))}")
        if driver.get("ios_ax_tree_expected") is not False:
            errors.append("driver_requirements.ios_ax_tree_expected must be false")

    parameters = data.get("parameters")
    valid_param_names: set[str] = set()
    if not isinstance(parameters, dict):
        errors.append("parameters must be an object")
    else:
        for name, spec in parameters.items():
            if not isinstance(spec, dict):
                errors.append(f"parameters.{name} must be an object")
                continue
            if set(spec.keys()) != {"type", "description", "default"}:
                errors.append(f"parameters.{name} must contain only type, description, default")
            ptype = spec.get("type")
            if not _is_enum_member(ptype, VALID_PARAM_TYPES):
                errors.append(f"parameters.{name}.type must be one of {sorted(VALID_PARAM_TYPES)}")
            else:
                _check_param_default(name, ptype, spec.get("default"), errors)
            desc = spec.get("description")
            if not isinstance(desc, str) or len(desc) < 5:
                errors.append(f"parameters.{name}.description must be at least 5 characters")
            valid_param_names.add(name)

    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        errors.append("steps must be a non-empty list")
        return errors

    seen_ids: set[str] = set()
    has_preflight = False

    for idx, step in enumerate(steps):
        prefix = f"steps[{idx}]"
        if not isinstance(step, dict):
            errors.append(f"{prefix} must be an object")
            continue

        s_missing = sorted(REQUIRED_STEP_KEYS - set(step.keys()))
        s_extra = sorted(set(step.keys()) - ALLOWED_STEP_KEYS)
        if s_missing:
            errors.append(f"{prefix} missing keys: {', '.join(s_missing)}")
        if s_extra:
            errors.append(f"{prefix} unexpected keys: {', '.join(s_extra)}")

        sid = step.get("id")
        if not isinstance(sid, str) or not SLUG_RE.match(sid):
            errors.append(f"{prefix}.id must be lowercase kebab-case")
        elif sid in seen_ids:
            errors.append(f"{prefix}.id '{sid}' is duplicated")
        else:
            seen_ids.add(sid)

        title_s = step.get("title")
        if not isinstance(title_s, str) or not (4 <= len(title_s) <= 100):
            errors.append(f"{prefix}.title must be 4-100 characters")

        phase = step.get("phase")
        if not _is_enum_member(phase, VALID_PHASES):
            errors.append(f"{prefix}.phase must be one of {sorted(VALID_PHASES)}")
        elif phase == "preflight":
            has_preflight = True

        risk = step.get("risk")
        if not _is_enum_member(risk, VALID_RISKS):
            errors.append(f"{prefix}.risk must be one of {sorted(VALID_RISKS)}")

        req_confirm = step.get("requires_confirmation")
        if not isinstance(req_confirm, bool):
            errors.append(f"{prefix}.requires_confirmation must be boolean")
        elif risk in ("requires_confirmation", "destructive") and req_confirm is not True:
            errors.append(
                f"{prefix} with risk '{risk}' must set requires_confirmation to true"
            )

        if risk == "destructive":
            errors.append(
                f"{prefix} uses forbidden risk 'destructive' (allow_app_deletion is false)"
            )

        if "parameter_ref" in step:
            pref = step["parameter_ref"]
            if not isinstance(pref, str) or pref not in valid_param_names:
                errors.append(f"{prefix}.parameter_ref '{pref}' is not defined in parameters")

        target = step.get("target")
        if not isinstance(target, dict):
            errors.append(f"{prefix}.target must be an object")
        else:
            t_allowed = {"surface", "app", "navigation_path", "label_aliases"}
            if not {"surface", "app", "navigation_path"}.issubset(target.keys()):
                errors.append(f"{prefix}.target missing surface, app, or navigation_path")
            t_extra = sorted(set(target.keys()) - t_allowed)
            if t_extra:
                errors.append(f"{prefix}.target unexpected keys: {', '.join(t_extra)}")
            if not _is_enum_member(target.get("surface"), VALID_SURFACES):
                errors.append(f"{prefix}.target.surface must be one of {sorted(VALID_SURFACES)}")
            if not isinstance(target.get("app"), str) or not target["app"].strip():
                errors.append(f"{prefix}.target.app must be a non-empty string")
            nav = target.get("navigation_path")
            if not isinstance(nav, list) or not all(isinstance(p, str) and p.strip() for p in nav):
                errors.append(f"{prefix}.target.navigation_path must be a list of non-empty strings")
            else:
                joined_nav = " ".join(nav).lower()
                for term in FORBIDDEN_NAV_TERMS:
                    if term in joined_nav:
                        errors.append(
                            f"{prefix}.target.navigation_path touches forbidden term '{term}'"
                        )
            if "label_aliases" in target:
                aliases = target["label_aliases"]
                if not isinstance(aliases, list) or not all(
                    isinstance(a, str) and a.strip() for a in aliases
                ):
                    errors.append(f"{prefix}.target.label_aliases must be a list of non-empty strings")
                else:
                    joined_aliases = " ".join(aliases).lower()
                    for term in FORBIDDEN_NAV_TERMS:
                        if term in joined_aliases:
                            errors.append(
                                f"{prefix}.target.label_aliases touches forbidden term '{term}'"
                            )

        action = step.get("action")
        if not _is_enum_member(action, VALID_ACTIONS):
            errors.append(f"{prefix}.action must be one of {sorted(VALID_ACTIONS)}")
        else:
            needed_cap = ACTION_CAPABILITY_MAP.get(action)
            if needed_cap and capabilities and needed_cap not in capabilities:
                errors.append(
                    f"{prefix}.action '{action}' requires driver capability '{needed_cap}'"
                )

        if not isinstance(step.get("params"), dict):
            errors.append(f"{prefix}.params must be an object")

        exp = step.get("expected_state")
        if not isinstance(exp, dict) or set(exp.keys()) != {"kind", "value"}:
            errors.append(f"{prefix}.expected_state must contain only kind and value")
        else:
            if not _is_enum_member(exp.get("kind"), VALID_EXPECTED_KINDS):
                errors.append(f"{prefix}.expected_state.kind is invalid")
            if not isinstance(exp.get("value"), str) or not exp["value"].strip():
                errors.append(f"{prefix}.expected_state.value must be non-empty")

        ver = step.get("verify")
        if not isinstance(ver, dict) or set(ver.keys()) != {"method", "assertion"}:
            errors.append(f"{prefix}.verify must contain only method and assertion")
        else:
            if not _is_enum_member(ver.get("method"), VALID_VERIFY_METHODS):
                errors.append(f"{prefix}.verify.method is invalid")
            if not isinstance(ver.get("assertion"), str) or len(ver["assertion"]) < 5:
                errors.append(f"{prefix}.verify.assertion must be at least 5 characters")

        if not _is_enum_member(step.get("on_mismatch"), VALID_ON_MISMATCH):
            errors.append(f"{prefix}.on_mismatch must be one of {sorted(VALID_ON_MISMATCH)}")

        rollback = step.get("rollback")
        if not isinstance(rollback, str) or len(rollback) < 3:
            errors.append(f"{prefix}.rollback must be at least 3 characters")

        if "notes" in step and not isinstance(step["notes"], str):
            errors.append(f"{prefix}.notes must be a string")

    if not has_preflight:
        errors.append("Manifest must include at least one 'preflight' step")

    return errors


def validate_file(path: Path) -> Tuple[bool, List[str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover
        return False, [f"Failed to parse JSON: {exc}"]
    errors = validate_manifest(data, source_path=path)
    return len(errors) == 0, errors


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate ios-setup-skills setup.json manifests.")
    parser.add_argument("paths", nargs="*", help="Path(s) to setup.json files")
    parser.add_argument("--all", action="store_true", help="Validate all presets/*/setup.json files")
    args = parser.parse_args(argv)

    targets: List[Path] = []
    if args.all or not args.paths:
        targets = sorted(PRESETS_DIR.glob("*/setup.json"))
    else:
        targets = [Path(p) for p in args.paths]

    if not targets:
        print("No setup.json files found.", file=sys.stderr)
        return 1

    failed = 0
    for target in targets:
        ok, errors = validate_file(target)
        if ok:
            print(f"OK   {target}")
        else:
            failed += 1
            print(f"FAIL {target}", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
