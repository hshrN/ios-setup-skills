---
name: ios-setup-skills
description: Clean and configure an iOS device deterministically through macOS iPhone Mirroring using Cua Driver or another open-source computer-use tool, and capture shareable structured iOS setup skills.
version: 0.1.0
metadata:
  platform: macos-host-to-ios-mirror
  target_os: ios
  schema: schema/ios-setup.schema.json
  validator: scripts/validate_setup.py
---

# ios-setup-skills

Operate **only** the iOS device shown inside macOS **iPhone Mirroring** (`com.apple.ScreenContinuity`) by executing a validated `presets/<slug>/setup.json` manifest—or by running a read-only inspection to author a new one.

## Route selection

1. Load the driver adapter matching the user's open-source computer-use tool:
   - Cua Driver (recommended): [`adapters/cua-driver.md`](adapters/cua-driver.md)
   - Other open-source driver: [`adapters/generic-computer-use.md`](adapters/generic-computer-use.md)
2. Follow the workflow that matches the request:
   - Apply a preset to the mirrored iPhone: [`workflows/run-preset.md`](workflows/run-preset.md)
   - Inspect an iPhone setup and create a shareable skill: [`workflows/capture-skill.md`](workflows/capture-skill.md)

## Non-negotiable rules

1. **Validate before executing.** Never run an unvalidated manifest. Confirm `python3 scripts/validate_setup.py presets/<slug>/setup.json` passes.
2. **Treat iPhone Mirroring as an opaque visual viewport.** Do not invent macOS accessibility element tokens for iOS controls inside the mirrored phone screen. Use host accessibility/menus only for the macOS window chrome, and use fresh screenshots + OCR/vision grounding for everything inside iOS.
3. **One exact window, one controller.** Bind to the single live `iPhone Mirroring` window. Never click another app or run two agents against the same screen.
4. **Confirm before risky changes.** Execute `read_only` steps freely to inspect state. Before executing any `requires_confirmation: true` or `destructive` step, pause and show the user the exact step, reason, and rollback path. Wait for explicit approval.
5. **No silent deletions.** Home Screen cleanup uses **Remove from Home Screen** (keeps apps in the App Library). Never tap **Delete App** unless explicitly requested and confirmed per app.
6. **Hard stop zones.** Stop immediately and hand control back to the user if you encounter a passcode prompt, Face ID request, Apple Account/iCloud sign-in, Wallet/payment sheet, eSIM/cellular removal, Find My, MDM, or Reset/Erase screens, or if the iPhone is physically unlocked and Mirroring pauses.
7. **Verify postconditions, not clicks.** A click returning success is not proof a setting changed. After every state-changing step, re-capture the mirrored window and compare against `expected_state`. If verification fails, follow `on_mismatch` (`retry_once`, `skip_and_log`, `ask_user`, or `abort`).
8. **Privacy on capture.** Never write personal photos, messages, contacts, email addresses, notification bodies, phone numbers, or raw screenshots into a generated preset or report.

## Output format

At the end of every run, return a concise structured summary:

- **Preset & version:** `id` / `version` / target iOS versions observed
- **Mode:** `dry_run` or `applied`
- **Changed & verified:** list of step IDs whose `expected_state` matched after re-capture
- **Skipped / declined:** steps skipped by rule, mismatch, or user choice
- **Blocked / manual:** steps stopped by auth, missing UI label, or `manual_step`
- **Next step:** smallest unresolved action or rollback pointer
