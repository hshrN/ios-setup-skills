# Workflow: Capture a Reusable iOS Setup Skill

Use this workflow when a user wants their computer-use agent to inspect their current iPhone setup (via macOS **iPhone Mirroring**) and turn it into a deterministic, shareable `presets/<slug>/setup.json` skill.

This workflow is **strictly read-only on the iPhone**. Do not change any setting or move any app while capturing.

## 1. Bind & verify read-only mode

1. Locate the single live `iPhone Mirroring` window (`com.apple.ScreenContinuity`).
2. Confirm Mirroring is active and unlocked. If locked or paused, ask the user to connect it.
3. Tell the user clearly that you will inspect only layout and setting states—no changes will be made and no screenshots will be saved into the repo.

## 2. Inspect structural setup areas (read-only)

Inspect in memory when possible. Keep any temporary scratch capture outside the repository, and record **abstract settings state** for the areas the user wants included:

- **Home Screen structure (`Command-1`):** number of pages, whether non-essential categories are kept off the Home Screen, dock role types (e.g., phone/messages/browser/notes), widget usage (minimal vs. rich).
- **Notifications (`Command-3` -> Settings -> Notifications):** Scheduled Summary status, Show Previews mode (`Always` / `When Unlocked` / `Never`), representative noisy app categories muted/batched.
- **Focus & Digital Health (Settings -> Focus, Settings -> Screen Time):** Focus mode roles (do not copy private names containing people, workplaces, or locations), Downtime enabled/disabled pattern, App Limits category pattern.
- **Display & Attention cues (Settings -> Accessibility -> Display & Text Size):** Color Filters / Grayscale state, Reduce Motion state, Auto-Brightness or Dark Mode choice.

## 3. Redact personal data (mandatory)

Use this checklist on the manifest, README, file names, and proposed attachments. The reusable part is the setting, not who or what was on screen.

- [ ] Keep raw screenshots out of the repository, commits, issues and PRs. Prefer inspecting in memory; if a scratch screenshot is necessary, keep it local and outside the checkout.
- [ ] Omit identifiable photos and wallpapers entirely. Describe a layout by widget or dock roles, not by describing the image.
- [ ] Remove messages, previews and notification contents, including sender names and contact details. Keep only the setting (for example, when previews appear).
- [ ] Omit email addresses, Apple Account IDs, Wi-Fi names, carrier names and phone numbers. None is needed to reproduce a layout.
- [ ] Replace private Focus names with a generic role such as `Sleep`. Use app categories instead of a personal app list.
- [ ] Delete scratch screenshots and temporary OCR text once the abstract state is recorded, even if capture is cancelled. Check the proposed files again: no personal data or images should remain.

### Sanitized worked example

**Before (fictional):** Settings shows “Show Previews: When Unlocked”; a banner also shows `[sender]` and `[message]`. Those placeholders stand for details that should never be transcribed.

**Redacted abstraction:** Keep the selected preview policy, not the banner or its contents. This example manifest asks the user to check the setting; it does not change the phone or save an image.

```json
{
  "schema_version": "1.0",
  "id": "preview-policy", "title": "Check notification previews", "version": "0.1.0",
  "category": "notifications", "ios_versions": ["18+"],
  "platform": {"target_os": "ios", "host_os": "macos", "bridge": "iphone-mirroring"},
  "summary": "Check when notification previews are shown without recording notifications.",
  "safety": {"allow_app_deletion": false, "default_app_cleanup": "none",
            "requires_preflight_plan": true, "stop_on_auth_prompt": true, "privacy_redacted": true},
  "driver_requirements": {"recommended": "iPhone Mirroring", "capabilities": ["window_targeting"], "ios_ax_tree_expected": false},
  "parameters": {},
  "steps": [
    {
      "id": "check-window", "title": "Verify the mirroring window", "phase": "preflight",
      "risk": "read_only", "requires_confirmation": false,
      "target": {"surface": "host_macos", "app": "iPhone Mirroring", "navigation_path": []},
      "action": "verify_window", "params": {},
      "expected_state": {"kind": "window_visible", "value": "iPhone Mirroring"},
      "verify": {"method": "window_check", "assertion": "One active mirroring window is visible."},
      "on_mismatch": "abort", "rollback": "None; read-only."
    },
    {
      "id": "check-previews", "title": "Read the preview policy", "phase": "notifications",
      "risk": "read_only", "requires_confirmation": false,
      "target": {"surface": "ios_mirror", "app": "Settings", "navigation_path": ["Notifications", "Show Previews"]},
      "action": "ask_user", "params": {},
      "expected_state": {"kind": "option_selected", "value": "When Unlocked"},
      "verify": {"method": "user_confirmation", "assertion": "The user confirms When Unlocked is selected."},
      "on_mismatch": "skip_and_log", "rollback": "None; no setting changed."
    }
  ]
}
```

## 4. Emit the structured skill

1. Choose a lowercase kebab-case `id` (for example `weekend-minimalist`).
2. Create:
   - `presets/<id>/setup.json` conforming strictly to [`schema/ios-setup.schema.json`](../schema/ios-setup.schema.json).
   - `presets/<id>/README.md` summarizing the setup goal, parameters, manual steps, and rollback notes.
3. Every captured setting becomes an ordered step with:
   - Exact `navigation_path` observed (plus `label_aliases` where iOS versions differ).
   - Conservative `risk` (`read_only`, `reversible`, or `requires_confirmation`).
   - Concrete `expected_state` and `verify` assertion.
   - Safe `on_mismatch` and plain-English `rollback`.
4. Set `safety.allow_app_deletion: false`, `safety.requires_preflight_plan: true`, `safety.stop_on_auth_prompt: true`, and `safety.privacy_redacted: true`.

## 5. Validate & share

```bash
python3 scripts/validate_setup.py presets/<id>/setup.json
python3 -m unittest discover -s tests -v
```

**Stop before sharing or opening a PR.** A passing validator checks structure, not privacy. Show the user the exact redacted `setup.json`, `README.md`, and file list. Ask for explicit confirmation that these files may be shared with the intended audience. Without confirmation, keep the draft local. If the files or audience change, ask again. See [`CONTRIBUTING.md`](../CONTRIBUTING.md).
