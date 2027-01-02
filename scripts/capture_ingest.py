from __future__ import annotations

from redaction_policy import BUNDLE_ID, SCREENS, PolicyBlocked, inspect_capture, audit_preset
from studio_manifest import new_preset, require_manifest

DRAFT_ID = "captured-setup"

def target(app, path):
    return {"surface": "host_macos" if app == "iPhone Mirroring" else "ios_mirror",
            "app": app, "navigation_path": list(path)}

def step(step_id, title, phase, risk, where, action, params, kind, value, assertion, rollback):
    return {
        "id": step_id, "title": title, "phase": phase, "risk": risk,
        "requires_confirmation": risk == "requires_confirmation",
        "target": where, "action": action, "params": params,
        "expected_state": {"kind": kind, "value": value},
        "verify": {"method": "user_confirmation" if action in ("ask_user", "manual_step") else
                   ("window_check" if action == "verify_window" else "screenshot_visual"),
                   "assertion": assertion},
        "on_mismatch": "abort",
        "rollback": rollback,
    }

def display_value(value):
    if type(value) is bool:
        return "Enabled" if value else "Disabled"
    if isinstance(value, list):
        return ", ".join(value) if value else "None"
    return str(value)

def check_step(screen, key, value, phase, app, path, title):
    expected = display_value(value)
    return step(f"check-{screen}-{key.replace('_', '-')}", title, phase, "read_only",
                target(app, path), "ask_user", {},
                "user_confirmed", expected,
                "Review the abstract setting and confirm it matches the intended setup, without recording names or private details.",
                "No setting change. Stop if the observation or its context is uncertain.")

def change_step(screen, key, phase, path, title, action, params, expected_kind, expected):
    return step(f"review-{screen}-{key.replace('_', '-')}", title, phase, "requires_confirmation",
                target("Settings", path), action, params, expected_kind, expected,
                "Review the exact setting and verify its selected value using fresh, redacted visual evidence.",
                "Record the actual prior value first. If a later confirmed change is verified, restore only that value after review.")

def convert_setting(screen, key, value):
    home = ["Home Screen"]
    library = ["Settings", "Home Screen & App Library", "Newly Downloaded Apps"]
    notifications = ["Settings", "Notifications"]
    color = ["Settings", "Accessibility", "Display & Text Size", "Color Filters"]
    if screen == "home-screen":
        if key == "newly_downloaded_apps_destination":
            return change_step(screen, key, "settings", library, "Review newly downloaded apps destination",
                               "select_option", {"option": value}, "option_selected", value)
        titles = {"pages": "Check Home Screen page count", "dock_roles": "Check generic dock roles",
                  "widget_usage": "Check abstract widget layout", "off_home_categories": "Check off-home app categories"}
        return check_step(screen, key, value, "home_screen", "Home Screen", home, titles[key])
    if screen == "notifications":
        if key == "show_previews":
            return change_step(screen, key, "notifications", notifications + ["Show Previews"],
                               "Review notification preview setting", "select_option", {"option": value},
                               "option_selected", value)
        if key == "scheduled_summary":
            return change_step(screen, key, "notifications", notifications + ["Scheduled Summary"],
                               "Review Scheduled Summary switch", "toggle_switch", {"state": "on" if value else "off"},
                               "toggle_state", "Scheduled Summary = " + ("ON" if value else "OFF"))
        return check_step(screen, key, value, "notifications", "Settings", notifications, "Check muted app categories")
    if screen == "focus":
        return check_step(screen, key, value, "focus", "Settings", ["Settings", "Focus"], "Check generic Focus roles")
    if screen == "screen-time":
        name = "Downtime" if key == "downtime_enabled" else "App Limits"
        return check_step(screen, key, value, "focus", "Settings", ["Settings", "Screen Time", name],
                          "Check abstract Screen Time setting")
    if key == "reduce_motion":
        return change_step(screen, key, "display", ["Settings", "Accessibility", "Motion", "Reduce Motion"],
                           "Review Reduce Motion switch", "toggle_switch", {"state": "on" if value else "off"},
                           "toggle_state", "Reduce Motion = " + ("ON" if value else "OFF"))
    if key == "color_filter":
        if value == "grayscale":
            return change_step(screen, key, "display", color + ["Grayscale"], "Review Grayscale filter",
                               "toggle_switch", {"state": "on", "filter": "Grayscale"},
                               "toggle_state", "Color Filters = ON (Grayscale)")
        return check_step(screen, key, value, "display", "Settings", color, "Check color filter choice")
    path = ["Settings", "Display & Brightness"] if key == "appearance" else ["Settings", "Accessibility", "Display & Text Size"]
    return check_step(screen, key, value, "display", "Settings", path, "Check display setting")

def ingest_capture(data):
    report, clean = inspect_capture(data)
    if clean is None:
        raise PolicyBlocked(report)
    manifest = new_preset(DRAFT_ID, "Captured setup draft",
                          "Review generic observed settings and their proposed actions offline before considering any changes.",
                          category="custom", ios_versions=[clean["ios_version"]])
    manifest["driver_requirements"]["capabilities"] = ["window_targeting", "screenshot", "ocr_or_vision", "pointer_click"]
    manifest["steps"] = [
        step("preflight-mirror-window", "Review the exact Mirroring window", "preflight", "read_only",
             target("iPhone Mirroring", ["iPhone Mirroring"]), "verify_window", {"bundle_id": BUNDLE_ID},
             "window_visible", "One live iPhone Mirroring window",
             "Confirm the exact window and stop on any unknown or protected screen.", "No changes made.")
    ]
    for screen, fields in SCREENS.items():
        captured = clean["screens"].get(screen, {})
        for key in fields:
            if key in captured:
                manifest["steps"].append(convert_setting(screen, key, captured[key]))
    manifest["steps"].append(
        step("review-draft-checkpoint", "Review draft questions before any changes", "verify", "read_only",
             target("iPhone Mirroring", ["Home Screen"]), "ask_user", {},
             "user_confirmed", "Draft reviewed separately",
             "Confirm the intended abstract settings, prior-state checkpoints, and manual handoffs.",
             "No changes made."))
    try:
        require_manifest(manifest, expected_id=DRAFT_ID)
    except ValueError:
        from redaction_policy import Audit
        blocked = Audit("capture")
        blocked.add("block", "generated-manifest-invalid")
        raise PolicyBlocked(blocked.report()) from None
    safety = audit_preset(manifest, expected_id=DRAFT_ID)
    if safety["status"] == "block":
        raise PolicyBlocked(safety)
    return manifest, report
