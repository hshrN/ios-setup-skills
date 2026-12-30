# Workflow: Capture a Reusable iOS Setup Skill

Use this workflow when a user wants their computer-use agent to inspect their current iPhone setup (via macOS **iPhone Mirroring**) and turn it into a deterministic, shareable `presets/<slug>/setup.json` skill.

This workflow is **strictly read-only on the iPhone**. Do not change any setting or move any app while capturing.

## 1. Bind & verify read-only mode

1. Locate the single live `iPhone Mirroring` window (`com.apple.ScreenContinuity`).
2. Confirm Mirroring is active and unlocked. If locked or paused, ask the user to connect it.
3. Tell the user clearly that you will inspect only layout and setting states—no changes will be made and no screenshots will be saved into the repo.

## 2. Inspect structural setup areas (read-only)

Capture temporary visual snapshots in memory/scratch only (never inside `presets/`), and record **abstract settings state** for the areas the user wants included:

- **Home Screen structure (`Command-1`):** number of pages, whether non-essential categories are kept off the Home Screen, dock role types (e.g., phone/messages/browser/notes), widget usage (minimal vs. rich).
- **Notifications (`Command-3` -> Settings -> Notifications):** Scheduled Summary status, Show Previews mode (`Always` / `When Unlocked` / `Never`), representative noisy app categories muted/batched.
- **Focus & Digital Health (Settings -> Focus, Settings -> Screen Time):** Focus mode roles (do not copy private names containing people, workplaces, or locations), Downtime enabled/disabled pattern, App Limits category pattern.
- **Display & Attention cues (Settings -> Accessibility -> Display & Text Size):** Color Filters / Grayscale state, Reduce Motion state, Auto-Brightness or Dark Mode choice.

## 3. Redact personal data (mandatory)

Before emitting any JSON or Markdown:

- **Strip** personal photos, wallpapers with identifiable people, message previews, contact names, email addresses, Apple Account IDs, Wi-Fi names, carrier/phone numbers, and notification contents.
- **Generalize** personal app lists into role categories (e.g., `social_media`, `short_video`, `news`, `games`) stored inside `parameters`, leaving the concrete list configurable by whoever applies the skill.
- **Rename** private Focus modes to generic labels (`Deep Work`, `Evening Wind-Down`, `Sleep`).
- **Delete** temporary scratch screenshots once the structured JSON has been drafted.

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

Review the generated `setup.json` and `README.md` with the user so they can confirm zero personal details leaked. Once approved, they can keep it locally or open a PR to share it with the community (see [`CONTRIBUTING.md`](../CONTRIBUTING.md)).
