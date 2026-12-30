# Contributing a Setup Skill

This repository acts as a PR-based library for sharing reproducible iOS setup presets. Every preset must pass schema validation and safety checks before merging.

## Adding a preset

To generate a validated draft instead of writing the two files by hand, run from the repo root:

```bash
python3 scripts/new_preset.py --id quiet-study --title "Quiet study" --category focus \
  --summary "Create a quieter setup for study sessions."
```

This creates `presets/quiet-study/{setup.json,README.md}` with two read-only steps and an untested-on-device notice. Use `--ios-version` to change the default target (`18+`) or `--out-dir` to try it outside the repository. Existing preset directories are refused unless you supply `--force`, which replaces only those two files.

1. Create a folder under `presets/<slug>/` (lowercase kebab-case, matching `id` in `setup.json`).
2. Add two files:
   - `presets/<slug>/setup.json` — the deterministic manifest conforming to [`schema/ios-setup.schema.json`](schema/ios-setup.schema.json).
   - `presets/<slug>/README.md` — a concise human-readable summary covering goals, what changes, what requires confirmation, and how to undo it.
3. Prefer capturing your starting point with [`workflows/capture-skill.md`](workflows/capture-skill.md) so settings labels and paths match real iOS screens.
4. Generalize personal details:
   - Use role-based categories (e.g., `social_media`, `short_video`, `news`) instead of assuming a stranger's exact installed app list.
   - Never commit screenshots, phone numbers, email addresses, Apple Account IDs, contacts, notification content, or personal Focus schedules with private names.
5. Run checks locally:

```bash
python3 scripts/validate_setup.py --all
python3 -m unittest discover -s tests -v
```

6. Open a pull request describing:
   - Which iOS version(s) and macOS version you tested on (or clearly state `untested on device` if proposing a draft preset).
   - Which steps are reversible vs. require confirmation.
   - Any version-specific Settings label differences.

## Safety rules for community presets

- Do not include steps that enter passwords, toggle Face ID/passcodes, sign in/out of Apple Account/iCloud, modify Wallet/payments, touch eSIM/cellular plans, disable Find My, modify MDM profiles, or erase/reset a device.
- Never use `Delete App` by default; prefer `Remove from Home Screen` so apps remain intact in the App Library.
- Any step that could remove user convenience significantly or change accessibility/display globally should either set `requires_confirmation: true` or clearly document rollback steps.
