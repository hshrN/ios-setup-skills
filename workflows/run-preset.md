# Workflow: Execute an iOS Setup Preset

Follow this loop strictly so runs stay predictable, reversible, and verifiable.

## 1. Validate the manifest

Run:

```bash
python3 scripts/validate_setup.py presets/<slug>/setup.json
```

If validation fails, stop and report the exact errors. Do not improvise missing steps.

## 2. Preflight & parameter resolution

1. Confirm `platform` is `ios` on `macos` via `iphone-mirroring`.
2. Check that the driver meets every item in `driver_requirements.capabilities`.
3. Locate the single live `iPhone Mirroring` window (`com.apple.ScreenContinuity`) and capture a baseline screenshot.
   - Check that the screen shows a usable iOS interface (not paused, locked, passcode, Face ID, or setup dialog).
   - If not usable, stop and ask the user to unlock/connect iPhone Mirroring.
4. Resolve `parameters` using user overrides where supplied, otherwise `default`.
5. Show the user a short **preflight plan** before mutating anything:
   - Preset ID, title, and version
   - Steps that will run automatically (`read_only` / `reversible`)
   - Steps requiring explicit confirmation (`requires_confirmation: true` or `manual_step`)
   - Resolved parameter values (for example, which app categories are targeted for Home Screen removal)

If the user requested a `dry_run`, stop after the preflight inspection and report what differs from `expected_state`.

## 3. Step execution loop

For each step in `steps` order:

1. **Gate check:**
   - If `requires_confirmation` is `true` or `risk` is `destructive`: pause, show `title`, `target.navigation_path`, `expected_state`, and `rollback`, and wait for explicit approval.
   - If `action` is `manual_step` or `ask_user`: prompt the user for the single needed action or choice and wait.
2. **Navigate deterministically:**
   - Use `Command-1` (Home Screen) or `Command-3` (Spotlight) when opening Settings or jumping home.
   - Match `target.navigation_path` labels (or any listed `label_aliases`) via fresh OCR/vision grounding.
   - Scroll at most a bounded number of times (default: 4) before declaring a label missing.
3. **Hard-stop check:**
   - Before every tap, confirm the screen is **not** a passcode prompt, Face ID prompt, Apple Account/iCloud page, Wallet/payment sheet, eSIM/cellular deletion screen, Find My, MDM, or Erase/Reset page.
   - If any appears, abort immediately and tell the user why.
4. **Act once:**
   - Perform the exact typed action (`tap_label`, `toggle_switch`, `select_option`, `long_press_label`, `move_to_app_library`, etc.).
   - Never tap `Delete App` unless a user explicitly asked to delete a named app and confirmed it.
5. **Verify postcondition:**
   - Re-capture the `iPhone Mirroring` window.
   - Check `verify.assertion` against `expected_state`.
   - Record status: `verified`, `already_set`, `skipped`, `blocked`, or `failed`.
6. **Handle mismatch (`on_mismatch`):**
   - `retry_once`: re-observe, retry the exact step once, re-verify. If it still fails, log as `failed` and continue only if safe.
   - `skip_and_log`: record reason and move to the next step.
   - `ask_user`: pause and describe what is actually on screen vs. expected.
   - `abort`: stop the entire run immediately and output the run report.

## 4. Final report

Summarize cleanly:

- Preset `id` / `version` and observed iOS version
- Mode (`dry_run` or `applied`)
- **Verified changes** (step ID + what changed)
- **Already matching** (no change needed)
- **Skipped / declined** (step ID + reason)
- **Blocked / manual follow-ups** (step ID + smallest user step)
- Rollback note pointing to any changed toggles
