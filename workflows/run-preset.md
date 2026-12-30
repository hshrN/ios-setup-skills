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
4. Resolve the declared `parameters` before listing any actions (see **Parameter decisions** below).
5. Show the user a short **preflight plan** before mutating anything:
   - Preset ID, title, and version
   - Steps that will run automatically (`read_only` / `reversible`)
   - Steps requiring explicit confirmation (`requires_confirmation: true` or `manual_step`)
   - Resolved parameter values (for example, which app categories are targeted for Home Screen removal)

If the user requested a `dry_run`, stop after the preflight inspection and report what differs from `expected_state`.

### Parameter decisions

- With no override, use the declared `default`. With an override, require a declared key and the declared type: `string`, `boolean`, `integer`, or `string_list` (an array of strings). Do not coerce `"false"` to a boolean or treat a boolean as an integer. For an unknown key or wrong type, stop at preflight and ask for a correction.
- A step's optional `parameter_ref` names one entry in `parameters`; it is not a substitution language. Check the resolved value against the step's `params`, `expected_state`, and `verify.assertion`. If the request conflicts with a fixed option or postcondition, show the conflict and leave the step unapplied. Do not rewrite the manifest or guess what would count as success.
- An override changes the plan, not the permission to act. Preview even the default choices. Neither a valid manifest nor a resolved value bypasses a step's confirmation or manual handoff.

## 3. Step execution loop

For each step in `steps` order:

1. **Gate check:**
   - If `requires_confirmation` is `true`: pause, show `title`, `target.navigation_path`, `expected_state`, and `rollback`, and wait for explicit approval.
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
   - Never tap `Delete App` in a preset run. The validator rejects destructive steps; confirmation is not an exception.
5. **Verify postcondition:**
   - Re-capture the `iPhone Mirroring` window.
   - Check `verify.assertion` against `expected_state`.
   - Record status: `verified`, `already_set`, `skipped`, `blocked`, or `failed`.
6. **Handle mismatch (`on_mismatch`):**
   - `retry_once`: re-observe, retry the exact step once, re-verify. If it still fails, log as `failed` and continue only if safe.
   - `skip_and_log`: record reason and move to the next step.
   - `ask_user`: pause and describe what is actually on screen vs. expected.
   - `abort`: stop the entire run immediately and output the run report.

### Checkpoint decisions

Before changing a setting, record its observed prior state in words. If it already matches, mark it `already_set` and do not act. If you cannot establish the state safely, pause rather than guessing. After a change, use the step's own `verify.method` and `verify.assertion`; a successful tap or a screenshot alone is not a verified result.

For a `capture_checkpoint` step, use its label and compare fresh evidence with its declared assertion. A saved baseline is not an observation of the final state. If the evidence is missing, ambiguous, or unsafe to capture, do not mark the checkpoint verified: follow `on_mismatch`, unless a hard stop requires ending the run. Keep raw screenshots out of the report and repository. Record only the step ID and a redacted observation, such as “Scheduled Summary off”.

## 4. Final report

Summarize cleanly:

- Preset `id` / `version` and observed iOS version
- Mode (`dry_run` or `applied`)
- **Verified changes** (step ID + what changed)
- **Already matching** (no change needed)
- **Skipped / declined** (step ID + reason)
- **Blocked / manual follow-ups** (step ID + smallest user step)
- **Failed** (step ID + assertion that did not hold)
- Rollback note pointing to any changed settings

### Rollback decisions

Use the changed step's `rollback` text and the observed prior state, not the preset default. Offer reversal only for changes actually made; exclude read-only checks, declines, and settings that were already correct. If an action may have changed something but verification failed, record the uncertainty and re-observe before proposing a reversal. Never claim it was unchanged or try a blind undo.

If the user asks to undo, review verified changes in reverse step order. Confirm the present state still matches the run's result, apply the same safety gates, restore the observed prior value, and verify it again. If the prior state is unknown or another change has intervened, stop and ask. A dry run has nothing to roll back.

## 5. Worked example: Calm Notifications

This is a paper rehearsal using [the bundled manifest](../presets/calm-notifications/setup.json), not a device transcript. The following JSON is the user's hypothetical **parameter overrides**, not a new manifest or CLI input file:

```json
{"urgent_app_roles": ["phone", "alarms"]}
```

Keep the other defaults: `show_previews_mode` is `"When Unlocked"` and `enable_scheduled_summary` is `true`. The narrowed list is a proposal for the user to review, not permission to silence other alerts. In a dry run, present the following plan and stop after preflight. Do not perform the later steps, save a final checkpoint, or report a change.

| Step ID (manifest order) | Expected value | Decision if an applied run is requested |
| --- | --- | --- |
| `preflight-mirror-window` | iPhone Mirroring connected and unlocked | Bind one usable window; stop on a lock or auth prompt. |
| `open-notifications-settings` | Show Previews | Check the screen before choosing any option. |
| `set-show-previews` | When Unlocked | If already selected, record `already_set`. If the prior choice were Never, record that first; after selecting, verify the checkmark. |
| `enable-scheduled-summary` | Scheduled Summary = ON | If off, ask before toggling. A decline means `skipped`, not ON. |
| `confirm-summary-apps` | User confirmed urgent apps and summary times | Ask for the actual choices. If Summary was declined, do not configure dependent apps or times. |
| `final-notifications-checkpoint` | final-notifications | Check the Notifications screen against the assertion. Do not report a skipped change as successful. |

**Example handoff:** In the hypothetical branch where Show Previews changed from Never to When Unlocked and Summary was declined, offer only to restore Show Previews to Never via Settings → Notifications → Show Previews. If the user requests it, verify the restored checkmark. The dry-run report instead says: no changes made; no rollback needed.
