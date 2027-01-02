from __future__ import annotations

import re
import unicodedata
from collections import Counter

from studio_manifest import StudioError, read_json_bytes, read_regular, validate

MAX_CAPTURE_BYTES = 256 * 1024
BUNDLE_ID = "com.apple.ScreenContinuity"
ROLES = frozenset(("phone", "messages", "camera", "notes", "calendar", "maps", "browser", "alarms", "utilities", "reading", "music"))
CATEGORIES = frozenset(("social_media", "short_video", "news", "shopping", "games", "entertainment", "utilities", "reading", "productivity"))
FOCUS_ROLES = frozenset(("sleep", "work", "personal", "study", "fitness", "driving", "do_not_disturb"))
VERSION = re.compile(r"(?:1[89]|2[0-9])(?:\.[0-9]{1,2}){0,2}\+?")
PROTECTED = {
    "passcode": ("passcode", "password", "pin", "pin code", "enter pin", "screen time pin"),
    "face-id": ("face id", "faceid", "touch id", "touchid", "biometric"),
    "icloud": ("icloud", "apple account", "apple id", "appleid"),
    "wallet": ("wallet", "apple pay", "payment sheet", "credit card"),
    "find-my": ("find my", "findmy"),
    "esim": ("esim", "e sim", "cellular plan", "mobile plan", "sim removal"),
    "mdm": ("mdm", "device management", "configuration profile", "management profile"),
    "erase-reset": ("erase", "factory reset", "reset iphone", "transfer or reset", "reset all settings"),
    "app-deletion": ("delete app", "uninstall app", "app deletion", "remove permanently"),
    "locked-or-paused": ("iphone locked", "mirroring paused", "unlock iphone", "lock screen prompt", "locked", "paused"),
}

DROP_FIELDS = frozenset((
    "private_focus_name", "focus_name", "app_names", "contact_names", "contact_details",
    "notification_text", "notification_body", "notification_preview", "message_body",
    "wifi_name", "ssid", "carrier_name", "account_identifier", "device_name", "device_identifier",
    "person_name", "email", "phone_number", "wallpaper_description", "location", "sender_name",
    "contact_name", "sender", "message", "wifi_ssid", "account_id", "apple_account_id", "device_id",
    "serial_number", "token", "carrier", "private_name",
))
RAW_FIELDS = frozenset(("screenshot", "screenshots", "raw_screenshot", "raw_screenshots",
                        "screenshot_path", "image", "image_data", "photo", "photos",
                        "wallpaper_image", "ocr", "raw_ocr", "ocr_text", "raw_text", "attachment"))

def normal(value):
    result = "".join(char for char in unicodedata.normalize("NFKC", value).casefold()
                     if unicodedata.category(char) != "Cf")
    return " ".join(re.findall(r"[a-z0-9]+", result))

def field_name(value):
    return normal(value).replace(" ", "_")

def stop_categories(value):
    if not isinstance(value, str):
        return ()
    text = " " + normal(value) + " "
    compact = text.replace(" ", "")
    matched = []
    for category, aliases in PROTECTED.items():
        if any(" " + normal(alias) + " " in text or (
            len(normal(alias).replace(" ", "")) >= 4
            and (category != "locked-or-paused" or " " in normal(alias)) and
            normal(alias).replace(" ", "") in compact
        ) for alias in aliases):
            matched.append(category)
    return tuple(sorted(matched))

PII_PATTERNS = {
    "email-address": re.compile(r"(?i)\b[^\s@]+@[^\s@]+\.[a-z]{2,}\b"),
    "phone-or-account-number": re.compile(r"(?<![a-zA-Z\d])(?:\+?\d[\d(). -]{6,}\d)(?![a-zA-Z\d])"),
    "credential": re.compile(r"(?i)\b(?:bearer\s+[\w.-]{5,}|(?:sk|ghp|github_pat|xox[baprs])-?[a-z0-9_-]{12,}|(?:api[_ -]?key|access[_ -]?token|secret|password)\s*[:=]\s*\S+)"),
    "network-or-device-identifier": re.compile(r"(?i)(?:\b(?:\d{1,3}\.){3}\d{1,3}\b|\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b|\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b|(?:https?|file|ftp)://\S+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:local|lan|internal|com|net|org|io|edu|gov)\b)"),
    "local-path": re.compile(r"(?i)(?:/(?:users|home|private|volumes)/|~/|[a-z]:\\)"),
}

class Audit:
    def __init__(self, kind):
        self.kind = kind
        self.findings = Counter()
        self.counts = {}

    def add(self, severity, category):
        self.findings[(severity, category)] += 1

    @property
    def status(self):
        if any(severity == "block" for severity, _ in self.findings):
            return "block"
        if self.findings:
            return "warn"
        return "pass"

    def report(self):
        return {
            "audit_version": 1,
            "kind": self.kind,
            "status": self.status,
            "counts": dict(sorted(self.counts.items())),
            "findings": [
                {"severity": severity, "category": category, "count": count}
                for (severity, category), count in sorted(self.findings.items())
            ],
            "execution": "offline_review_only",
        }

def check_pii(value, audit):
    if not isinstance(value, str) or value == BUNDLE_ID:
        return
    value = unicodedata.normalize("NFKC", value)
    for category, pattern in PII_PATTERNS.items():
        if pattern.search(value):
            audit.add("block", category)

def protected(value, audit):
    for category in stop_categories(value):
        audit.add("block", "protected-" + category)

def read_input(path, kind):
    try:
        return read_json_bytes(read_regular(path, limit=MAX_CAPTURE_BYTES), limit=MAX_CAPTURE_BYTES)
    except (OSError, StudioError, ValueError, RecursionError, UnicodeError):
        audit = Audit(kind)
        audit.add("block", "invalid-local-json")
        raise PolicyBlocked(audit.report()) from None

class PolicyBlocked(ValueError):
    def __init__(self, report):
        super().__init__("Input blocked by capture planner policy.")
        self.report = report

def lists_of(choices, maximum=20):
    def accept(value):
        return (isinstance(value, list) and len(value) <= maximum and
                all(isinstance(item, str) and item in choices for item in value) and
                len(value) == len(set(value)))
    return accept

def one_of(*choices):
    return lambda value: isinstance(value, str) and value in choices

def boolean(value):
    return type(value) is bool

SCREENS = {
    "home-screen": {
        "pages": lambda value: type(value) is int and 1 <= value <= 20,
        "dock_roles": lists_of(ROLES, 4),
        "widget_usage": one_of("none", "minimal", "rich"),
        "off_home_categories": lists_of(CATEGORIES),
        "newly_downloaded_apps_destination": one_of("App Library Only", "Add to Home Screen"),
    },
    "notifications": {
        "scheduled_summary": boolean,
        "show_previews": one_of("Always", "When Unlocked", "Never"),
        "muted_categories": lists_of(CATEGORIES),
    },
    "focus": {"roles": lists_of(FOCUS_ROLES)},
    "screen-time": {"downtime_enabled": boolean, "limited_categories": lists_of(CATEGORIES)},
    "display": {
        "color_filter": one_of("off", "grayscale", "other"),
        "reduce_motion": boolean,
        "appearance": one_of("light", "dark", "automatic"),
        "auto_brightness": boolean,
    },
}

def check_unused(value, audit):
    if isinstance(value, str):
        check_pii(value, audit)
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                check_pii(key, audit)
            check_unused(item, audit)
    elif isinstance(value, list):
        for item in value:
            check_unused(item, audit)

def unknown_field(key, value, audit):
    name = field_name(key) if isinstance(key, str) else ""
    if name in RAW_FIELDS:
        audit.add("block", "raw-capture-forbidden")
    elif name in DROP_FIELDS:
        audit.add("warn", "private-field-omitted")
    else:
        protected(key, audit)
        check_pii(key, audit)
        check_unused(value, audit)
        audit.add("block", "unrecognized-capture-field")

def inspect_capture(data):
    audit = Audit("capture")
    clean = {}
    if not isinstance(data, dict):
        audit.add("block", "invalid-capture-root")
        return audit.report(), None
    for key, value in data.items():
        if key not in ("capture_version", "ios_version", "screens"):
            unknown_field(key, value, audit)
    if type(data.get("capture_version")) is not int or data["capture_version"] != 1:
        audit.add("block", "invalid-capture-version")
    version = data.get("ios_version")
    if not isinstance(version, str) or not VERSION.fullmatch(version) or version.endswith("+"):
        check_unused(version, audit)
        audit.add("block", "invalid-observed-ios-version")
    screens = data.get("screens")
    if not isinstance(screens, list) or not (1 <= len(screens) <= len(SCREENS)):
        audit.add("block", "invalid-screen-list")
    else:
        audit.counts["screens"] = len(screens)
        for entry in screens:
            if not isinstance(entry, dict):
                audit.add("block", "invalid-screen")
                continue
            for key, value in entry.items():
                if key not in ("screen", "settings"):
                    unknown_field(key, value, audit)
            screen = entry.get("screen")
            protected(screen, audit)
            if not isinstance(screen, str) or screen not in SCREENS:
                check_unused(screen, audit)
                audit.add("block", "unrecognized-screen")
                continue
            if screen in clean:
                audit.add("block", "duplicate-screen")
                continue
            settings = entry.get("settings")
            if not isinstance(settings, dict) or not settings:
                audit.add("block", "invalid-settings")
                continue
            clean[screen] = {}
            for key, value in settings.items():
                if key not in SCREENS[screen]:
                    unknown_field(key, value, audit)
                    continue
                if not SCREENS[screen][key](value):
                    check_unused(value, audit)
                    if isinstance(value, str):
                        protected(value, audit)
                    audit.add("block", "invalid-abstract-setting")
                    continue
                clean[screen][key] = sorted(value) if isinstance(value, list) else value
    audit.counts["abstract_settings"] = sum(len(items) for items in clean.values())
    if not audit.counts["abstract_settings"]:
        audit.add("block", "no-usable-settings")
    return audit.report(), None if audit.status == "block" else {"ios_version": version, "screens": clean}

KNOWN_PATHS = {
    "iPhone Mirroring": {(), ("iPhone Mirroring",), ("Home Screen",)},
    "Home Screen": {("Home Screen",), ("Home Screen", "Remove App", "Remove from Home Screen")},
    "Settings": {
        ("Settings", "Home Screen & App Library"),
        ("Settings", "Home Screen & App Library", "Newly Downloaded Apps"),
        ("Settings", "Home Screen & App Library", "Notification Badges", "Show in App Library"),
        ("Settings", "Notifications"),
        ("Settings", "Notifications", "Show Previews"),
        ("Settings", "Notifications", "Scheduled Summary"),
        ("Settings", "Focus"),
        ("Settings", "Screen Time"),
        ("Settings", "Screen Time", "Downtime"),
        ("Settings", "Screen Time", "App Limits"),
        ("Settings", "Accessibility", "Display & Text Size"),
        ("Settings", "Accessibility", "Display & Text Size", "Color Filters"),
        ("Settings", "Accessibility", "Display & Text Size", "Color Filters", "Grayscale"),
        ("Settings", "Accessibility", "Motion", "Reduce Motion"),
        ("Settings", "Display & Brightness"),
    },
}
SAFE_ALIASES = frozenset(("Home Screen", "Remove from Home Screen"))
SAFE_OPTIONS = frozenset(("Always", "When Unlocked", "Never", "App Library Only", "Add to Home Screen", "Grayscale"))
SAFE_PARAMETER_NAMES = frozenset(("show_previews_mode", "enable_scheduled_summary", "urgent_app_roles",
                                  "enable_grayscale", "reduce_motion", "distracting_categories",
                                  "keep_on_home_roles", "remove_to_library_categories",
                                  "newly_downloaded_apps_destination"))
SAFE_PARAM_VALUES = ROLES | CATEGORIES | FOCUS_ROLES | SAFE_OPTIONS | frozenset(("on", "off", "none", "minimal", "rich", "light", "dark", "automatic"))

def known_target(step):
    target = step["target"]
    app = target["app"]
    path = tuple(target["navigation_path"])
    correctly_scoped = (target["surface"] == "host_macos") == (app == "iPhone Mirroring")
    return (correctly_scoped and path in KNOWN_PATHS.get(app, set()) and
            all(alias in SAFE_ALIASES for alias in target.get("label_aliases", [])))

PARAMETER_RULES = {
    "show_previews_mode": ("string", one_of("Always", "When Unlocked", "Never")),
    "enable_scheduled_summary": ("boolean", boolean),
    "urgent_app_roles": ("string_list", lists_of(ROLES)),
    "enable_grayscale": ("boolean", boolean),
    "reduce_motion": ("boolean", boolean),
    "distracting_categories": ("string_list", lists_of(CATEGORIES)),
    "keep_on_home_roles": ("string_list", lists_of(ROLES)),
    "remove_to_library_categories": ("string_list", lists_of(CATEGORIES)),
    "newly_downloaded_apps_destination": ("string", one_of("App Library Only", "Add to Home Screen")),
}

def safe_parameter(name, spec):
    contract = PARAMETER_RULES.get(name)
    if contract is None or spec.get("type") != contract[0] or not contract[1](spec.get("default")):
        return None
    value = spec["default"]
    return list(value) if isinstance(value, list) else value

def scan_protected(value, audit):
    if isinstance(value, dict):
        for key, item in value.items():
            protected(key, audit)
            scan_protected(item, audit)
    elif isinstance(value, list):
        for item in value:
            scan_protected(item, audit)
    else:
        protected(value, audit)

def action_shape(step):
    action, params = step["action"], step["params"]
    path = tuple(step["target"]["navigation_path"])
    if action == "verify_window":
        return (step["target"]["surface"] == "host_macos" and step["target"]["app"] == "iPhone Mirroring"
                and path in ((), ("iPhone Mirroring",)) and (params == {} or params == {"bundle_id": BUNDLE_ID}))
    if action == "shortcut":
        return (step["target"]["surface"] == "host_macos" and path == ("Home Screen",)
                and params == {"keys": "Command-1"})
    if action == "open_spotlight":
        return step["target"]["app"] == "Settings" and params == {"shortcut": "Command-3", "query": "Settings"}
    if action == "toggle_switch":
        if path[-1:] not in (("Scheduled Summary",), ("Show in App Library",), ("Reduce Motion",), ("Grayscale",), ("Color Filters",)):
            return False
        if path[-1:] == ("Grayscale",):
            return params == {"state": "on", "filter": "Grayscale"}
        return set(params) == {"state"} and params["state"] in ("on", "off")
    if action == "select_option":
        if not (set(params) == {"option"} and isinstance(params["option"], str)):
            return False
        return (path[-1:] == ("Show Previews",) and params["option"] in ("Always", "When Unlocked", "Never") or
                path[-1:] == ("Newly Downloaded Apps",) and params["option"] in ("App Library Only", "Add to Home Screen"))
    if action == "move_to_app_library":
        return (params == {"never_tap": ["Delete App"]} and step["requires_confirmation"] is True and
                step["risk"] == "requires_confirmation" and path[-1:] == ("Remove from Home Screen",))
    if action in ("ask_user", "manual_step"):
        return set(params).issubset({"prompt", "reason"}) and all(isinstance(v, str) for v in params.values())
    if action == "capture_checkpoint":
        return set(params) == {"label"} and isinstance(params["label"], str)
    return False

def audit_preset(data, expected_id=None):
    audit = Audit("preset")
    try:
        errors = validate(data, expected_id=expected_id)
    except (StudioError, TypeError, ValueError, RecursionError, UnicodeError):
        errors = ["invalid"]
    if errors:
        audit.add("block", "invalid-preset")
        if isinstance(data, dict) and isinstance(data.get("steps"), list):
            for step in data["steps"]:
                if isinstance(step, dict) and isinstance(step.get("target"), dict):
                    scan_protected(step["target"], audit)
        return audit.report()
    def scan(value):
        if isinstance(value, dict):
            for key, item in value.items():
                name = field_name(key)
                if name in RAW_FIELDS:
                    audit.add("block", "raw-capture-forbidden")
                elif name in DROP_FIELDS:
                    audit.add("block", "residual-private-field")
                check_pii(key, audit)
                scan(item)
        elif isinstance(value, list):
            for item in value:
                scan(item)
        else:
            check_pii(value, audit)
    scan(data)
    audit.counts["steps"] = len(data["steps"])
    audit.counts["parameters"] = len(data["parameters"])
    if not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", data["version"]):
        audit.add("warn", "version-review-required")
    if not all(VERSION.fullmatch(version) for version in data["ios_versions"]):
        audit.add("warn", "version-review-required")
    for name, entry in data["parameters"].items():
        if safe_parameter(name, entry) is None:
            audit.add("warn", "unprojected-parameter")
    for step in data["steps"]:
        target = step["target"]
        for value in [target["app"], *target["navigation_path"], *target.get("label_aliases", [])]:
            protected(value, audit)
        for key, value in step["params"].items():
            if key in ("prompt", "reason"):
                if value != "Screen Time may require the device or Screen Time passcode, which agents must never enter.":
                    scan_protected(value, audit)
            elif key != "never_tap":
                protected(key, audit)
                scan_protected(value, audit)
            if key == "never_tap" and not (step["action"] == "move_to_app_library" and value == ["Delete App"]):
                audit.add("block", "unrecognized-stop-rule")
        if not known_target(step):
            audit.add("warn", "target-needs-manual-review")
        try:
            recognized = action_shape(step)
        except (TypeError, KeyError):
            recognized = False
        if not recognized:
            audit.add("warn", "action-needs-manual-review")
        if step["action"] == "move_to_app_library" and not recognized:
            audit.add("block", "unsafe-home-cleanup")
        if step["risk"] == "read_only" and step["action"] in ("toggle_switch", "select_option", "move_to_app_library"):
            audit.add("block", "misclassified-mutation")
    first = data["steps"][0]
    if (first["phase"] != "preflight" or first["action"] != "verify_window" or first["risk"] != "read_only"
            or not known_target(first) or not action_shape(first)):
        audit.add("block", "missing-initial-window-gate")
    return audit.report()
