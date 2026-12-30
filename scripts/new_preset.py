#!/usr/bin/env python3
"""Create a validated, read-only starter preset without connecting to a device."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import validate_setup


def starter(args):
    common = {
        "risk": "read_only",
        "requires_confirmation": False,
        "target": {
            "surface": "host_macos",
            "app": "iPhone Mirroring",
            "navigation_path": ["iPhone Mirroring"],
        },
        "on_mismatch": "abort",
        "rollback": "No device settings were changed.",
    }
    data = {
        "schema_version": "1.0",
        "id": args.id,
        "title": args.title,
        "version": "0.1.0",
        "category": args.category,
        "platform": {"target_os": "ios", "host_os": "macos", "bridge": "iphone-mirroring"},
        "ios_versions": [args.ios_version],
        "summary": args.summary,
        "safety": {
            "allow_app_deletion": False,
            "default_app_cleanup": "none",
            "requires_preflight_plan": True,
            "stop_on_auth_prompt": True,
            "privacy_redacted": True,
        },
        "driver_requirements": {
            "recommended": "cua-driver",
            "capabilities": ["window_targeting", "screenshot"],
            "ios_ax_tree_expected": False,
        },
        "parameters": {},
        "steps": [
            {
                **common,
                "id": "verify-mirror-window",
                "title": "Verify iPhone Mirroring is ready",
                "phase": "preflight",
                "action": "verify_window",
                "params": {"bundle_id": "com.apple.ScreenContinuity"},
                "expected_state": {"kind": "window_visible", "value": "Active mirrored iPhone"},
                "verify": {
                    "method": "window_check",
                    "assertion": "One active mirroring window is visible without an authentication prompt.",
                },
            },
            {
                **common,
                "id": "capture-checkpoint",
                "title": "Capture a redacted checkpoint",
                "phase": "verify",
                "action": "capture_checkpoint",
                "params": {"label": "starter-checkpoint"},
                "expected_state": {"kind": "checkpoint_saved", "value": "starter-checkpoint"},
                "verify": {
                    "method": "screenshot_visual",
                    "assertion": "The checkpoint shows the expected screen without personal information.",
                },
            },
        ],
    }
    if args.author is not None:
        data["author"] = args.author
    return data


def scaffold(args):
    if not validate_setup.SLUG_RE.fullmatch(args.id):
        raise ValueError("--id must be a lowercase kebab-case slug")

    root = args.out_dir
    dest = root / args.id
    if root.is_symlink() or dest.is_symlink():
        raise ValueError("refusing to write through a symlink")
    if dest.exists() and not args.force:
        raise ValueError(f"{dest} already exists (use --force to replace the two starter files)")
    if dest.exists() and not dest.is_dir():
        raise ValueError(f"{dest} is not a directory")
    names = ("setup.json", "README.md")
    for name in names:
        path = dest / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"refusing to replace a non-regular file: {path}")

    # Validate the actual bytes, including the slug directory, before touching a preset.
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as tmp:
        staged = Path(tmp) / args.id
        staged.mkdir()
        manifest = staged / "setup.json"
        manifest.write_text(json.dumps(starter(args), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        ok, errors = validate_setup.validate_file(manifest)
        if not ok:
            raise ValueError("invalid preset: " + "; ".join(errors))
        (staged / "README.md").write_text(
            f"# {args.title}\n\n{args.summary}\n\n"
            f"**Draft, untested on device.** Target iOS: {args.ios_version}.\n\n"
            "The starter only checks the mirroring window and captures a redacted checkpoint. "
            "It does not change device settings; there is nothing to roll back.\n",
            encoding="utf-8",
        )
        dest.mkdir(exist_ok=args.force)
        for name in names:
            (staged / name).replace(dest / name)
    return dest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True, help="lowercase kebab-case preset identifier")
    parser.add_argument("--title", required=True)
    parser.add_argument("--category", choices=sorted(validate_setup.VALID_CATEGORIES), required=True)
    parser.add_argument("--summary", required=True)
    parser.add_argument("--author")
    parser.add_argument("--ios-version", default="18+")
    parser.add_argument("--out-dir", type=Path, default=Path("presets"))
    parser.add_argument("--force", action="store_true", help="replace setup.json and README.md only")
    args = parser.parse_args(argv)
    try:
        dest = scaffold(args)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Created and validated {dest / 'setup.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
