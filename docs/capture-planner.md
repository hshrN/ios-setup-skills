# Offline capture planner

The capture planner consumes **abstract local JSON only**. It never connects to a phone, invokes computer use, captures images, clicks, enters text, changes settings, or authorizes anything. Use an already redacted, manually prepared abstract observation. Do not put actual personal captures in this repository. The examples under [tests/fixtures/capture](../tests/fixtures/capture/) are fictional.

## Input contract

Capture version 1 is a JSON object containing `capture_version: 1`, an observed numeric `ios_version` (for example, `"26.2"`), and `screens`: at most one entry per supported screen. Each entry contains a `screen` key and a `settings` object. Only these field names, types, and fixed abstract values are accepted.

| Screen | Fields |
| --- | --- |
| home-screen | `pages` (integer 1–20); `dock_roles` (at most four roles); `widget_usage` (none/minimal/rich); `off_home_categories` (categories); `newly_downloaded_apps_destination` (App Library Only/Add to Home Screen) |
| notifications | `scheduled_summary` (boolean); `show_previews` (Always/When Unlocked/Never); `muted_categories` (categories) |
| focus | `roles` (sleep/work/personal/study/fitness/driving/do_not_disturb) |
| screen-time | `downtime_enabled` (boolean); `limited_categories` (categories) |
| display | `color_filter` (off/grayscale/other); `reduce_motion` (boolean); `appearance` (light/dark/automatic); `auto_brightness` (boolean) |

Generic app roles: phone, messages, camera, notes, calendar, maps, browser, alarms, utilities, reading, music. Generic categories: social_media, short_video, news, shopping, games, entertainment, utilities, reading, productivity. Lists must contain unique members. These are abstractions, not raw app names or lists of people.

A simple, synthetic example:

```json
{"capture_version":1,"ios_version":"26.2","screens":[{"screen":"notifications","settings":{"show_previews":"Never","scheduled_summary":false}}]}
```

The policy statuses are **pass** (recognized abstract data), **warn** (a recognized private field was omitted, or an existing manifest requires manual review), and **block** (unsafe, unrecognized or invalid input). Raw screenshot/OCR/image fields and protected screens are always blocked. The policy recognizes common email, phone, credential, network identifier and path patterns, plus structured private fields. It cannot identify every human name or semantic personal detail. Capture observations are therefore a strict allowlist; unrecognized content is never copied into a draft. For manifest reviews, only known safe action/target/parameter values are projected. Other free text stays local and must be reviewed separately. Audit output includes only classifications and counts, never literal captured strings, original field names, original paths, or parser/validator exception text.

## CLI

Run from the repository root, using a fresh directory outside the checkout.

```sh
scratch="$(mktemp -d)"
mkdir "$scratch/captured-setup"
python3 scripts/capture_cli.py audit --capture tests/fixtures/capture/synthetic.json --format json
python3 scripts/capture_cli.py ingest --capture tests/fixtures/capture/synthetic.json --out "$scratch/captured-setup/setup.json"
python3 scripts/validate_setup.py "$scratch/captured-setup/setup.json"
python3 scripts/capture_cli.py audit --preset presets/minimal-home/setup.json --format json
python3 scripts/capture_cli.py plan --preset "$scratch/captured-setup/setup.json" --format json
python3 scripts/capture_cli.py diff --before presets/minimal-home/setup.json --after "$scratch/captured-setup/setup.json" --format markdown
python3 scripts/capture_cli.py preview --preset "$scratch/captured-setup/setup.json" --html-out "$scratch/preview.html"
```

The draft ID is fixed to `captured-setup` to avoid carrying identifiers from observations. Both the existing safety validator and the checked-in JSON schema validate the generated draft. The CLI never modifies input files or overwrites output. Outputs must be outside the checkout; the output parent must already exist. JSON and Markdown are deterministic. Exit 0 means pass/warn or a generated review; exit 2 means blocked input, unsafe output, or invalid arguments. No output file is created on a block.

## Plan review and safety

Captured abstract layout, private Focus role names, app categories, Screen Time and other unsupported details become manual or read-only checks. Supported basic switches and options become **proposals requiring explicit confirmation**, using the existing manifest's target and typed action vocabulary. The planner does not infer exact private app names, dates, accounts, or device state. App deletion is always disabled. The plan references source steps by ordinal, does not copy freeform prompts/notes, and identifies unrecognized targets/actions or inconsistent parameter/postcondition combinations for local review.

The dry-run adapter is a stub targeting only `com.apple.ScreenContinuity`; every binding, observation, dispatch, verification and rollback method refuses execution. For any separate future execution, review the whole plan, bind a single correct window, observe fresh screen state, stop on protected or unknown screens, record verified prior values, require explicit confirmations and manual handoffs, and compare the expected postcondition afterward. Stop on passcode or biometric prompts, iCloud/Apple Account, Wallet/payment, Find My, eSIM/cellular, MDM/device management, Erase/Reset, app deletion, locked or paused screens. These are stop conditions, never instructions to navigate there. Do not enter credentials. Home cleanup can only be a proposed move to App Library after a separate exact-list confirmation; never uninstall. A dry run has no changes to reverse. Rollback requires a separately verified prior value and review in reverse order.

Plan diffs compare safe projected steps by ordinal and show summary counts and changed source sections. Free text changes are flagged for local review without exposing the changed wording. Removed or weakened confirmation requirements are not authorization. Preview is a single escaped static HTML file with a restrictive Content Security Policy, SHA-256-authorized embedded CSS, no scripts, images, forms, requests, or external links.

## Tests / evidence

```sh
python3 scripts/validate_setup.py --all
python3 -m unittest discover -s tests -v
```

No live iPhone Mirroring session, physical phone, screenshot, or setting was tested. The offline contract suite covers synthetic captures, policy rejections, schema/validator conformance, deterministic safe plans and diffs, and strict CSP/escaped HTML. Review any locally generated manifest before sharing, as required by [the capture workflow](../workflows/capture-skill.md).
