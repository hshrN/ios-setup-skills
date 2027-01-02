# ios-setup-skills

Structured, deterministic agent skills for cleaning and configuring iOS devices through macOS **iPhone Mirroring** and open-source computer-use tools (such as [Cua Driver](https://github.com/trycua/cua/tree/main/libs/cua-driver/rust)).

Instead of giving an agent a vague prompt like "make my iPhone minimal," each setup is stored as a **schema-validated `setup.json` manifest** paired with a human-readable `README.md`. Every step declares its exact navigation path, action type, risk level, expected postcondition, mismatch rule, and rollback instruction.

> **Status:** v0.2 candidate with an offline Preset Studio. The schema, zero-dependency validator, workflows, starter presets, review tools, and local gallery are available. Live end-to-end execution against a physical iPhone Mirroring session remains unverified; the Studio never executes presets.

## Why structured skills?

macOS iPhone Mirroring (`com.apple.ScreenContinuity`) renders the phone screen inside an opaque view rather than exposing individual iOS buttons and toggles in the macOS Accessibility tree. That makes free-form computer-use prompts brittle.

This repo separates responsibilities cleanly:

- **Host driver (`cua-driver` or similar):** Locates the exact iPhone Mirroring window, invokes native macOS shortcuts/menus, captures targeted screenshots, and sends input.
- **Vision / OCR grounding:** Reads the current iOS screen label and state inside the mirrored viewport. Never assumes hard-coded pixel coordinates.
- **Deterministic skill manifest (`setup.json`):** Tells the agent the exact sequence, safety boundary, visual postcondition to verify, and what to do on any mismatch.

## Requirements

- A Mac running macOS Sequoia or later with **iPhone Mirroring** already paired, unlocked/connected, and open.
- An iPhone running iOS 18 or later (settings labels note version sensitivity in each preset).
- An open-source computer-use tool:
  - Recommended: [Cua Driver](https://cua.ai/docs/cua-driver) (`adapters/cua-driver.md`)
  - Or any open-source tool implementing screenshot + click/scroll/shortcut primitives (`adapters/generic-computer-use.md`)
- Python 3.9+ (standard library only) to validate presets.

## Quickstart

### 1. Validate the bundled presets

```bash
git clone https://github.com/hshrN/ios-setup-skills.git
cd ios-setup-skills
python3 scripts/validate_setup.py --all
```

Run the unit tests:

```bash
python3 -m unittest discover -s tests -v
```

### 2. Run a preset with your agent

Point your computer-use agent at [`SKILL.md`](SKILL.md) and name a preset:

- [`presets/minimal-home`](presets/minimal-home/README.md) — Clear home-screen clutter to the App Library, hide notification badges, and leave only essential utilities visible.
- [`presets/digital-health`](presets/digital-health/README.md) — Reduce visual pulls and interruption loops using Grayscale/Color Filters, calmer Focus/Downtime defaults, and distracting-app removal from the Home Screen.
- [`presets/calm-notifications`](presets/calm-notifications/README.md) — Move non-urgent alerts into Scheduled Summary, hide lock-screen previews, and reduce badge noise.

The agent must run the preflight check first, show you a summary of planned changes, confirm any step marked `requires_confirmation: true`, verify each postcondition, and stop immediately on passcode prompts or unexpected screens.

### 3. Capture and share your own iOS setup

Use [`workflows/capture-skill.md`](workflows/capture-skill.md) to have your computer-use agent inspect your current iPhone setup (read-only), strip personal data, generate a new `presets/<slug>/setup.json` and `README.md`, and validate it locally. Then open a pull request following [`CONTRIBUTING.md`](CONTRIBUTING.md).

### 4. Turn a local run log into a report

Save a UTF-8 JSON log with the run's mode (`dry_run` or `applied`), observed iOS version, and one result per **reported** step. For example, a minimal `run.json` for `digital-health`:

```json
{"mode":"dry_run","observed_ios_version":"18.2","results":[{"step_id":"preflight-mirror-window","status":"verified","note":"Mirroring window visible"}]}
```

```bash
python3 scripts/build_report.py presets/digital-health/setup.json run.json --output report.md
```

Omit `--output` to print Markdown to stdout. Use `verified`, `already_set`, `skipped`, `blocked` or `failed`; `note` and `observed_state` are optional. Missing results are listed as not reported. The tool validates the preset and formats the supplied log offline. It does not operate an iPhone or independently verify a change. Keep observations free of personal data before sharing.

## Preset Studio (offline)

Preset Studio provides a single standard-library CLI for drafting, validating, comparing, auditing, exporting, and inspecting preset files without connecting to or changing an iPhone.

```bash
python3 scripts/preset_studio.py list
python3 scripts/preset_studio.py validate
python3 scripts/preset_studio.py inspect digital-health --format markdown
python3 scripts/preset_studio.py diff digital-health calm-notifications --format markdown
python3 scripts/preset_studio.py review --output-dir studio-review
```

Open the generated `studio-review/preview.html` locally to browse steps, filter presets and compare their safety-affecting differences. The review directory also contains the batch validation and audit reports, a reproducible ZIP bundle, and an artifact hash receipt.

Use `bundle verify` before importing any archive; `bundle import --dry-run` previews local destination conflicts without writing files. Drafts use explicit new output directories and never overwrite source manifests. All safety and confirmation rules remain in force; a generated plan, report or preview is not authorization to execute it.

See [Preset Studio guide](docs/preset-studio.md) for authoring, portability, archive rules, deterministic output and offline verification.

## Safety boundaries

Every preset and workflow enforces these defaults:

- **iOS only** — no Android or macOS-wide rewrites outside the iPhone Mirroring window.
- **No silent app deletion** — Home Screen cleanup uses **Remove from Home Screen** (keeps apps in the App Library with zero data loss). Any `destructive` step requires explicit `requires_confirmation: true` and human approval before running.
- **Off-limits system areas** — the validator rejects steps targeting passwords, Face ID/passcode, Apple Account/iCloud credentials, Wallet/payments, eSIM/cellular plan removal, Find My, MDM profiles, or factory reset/erase actions.
- **Privacy on capture** — exported presets never store screenshots, contacts, messages, email addresses, account identifiers, phone numbers, or notification bodies.
- **Stop on auth** — passcode prompts, Face ID requests, or paused Mirroring sessions pause the run for the user to handle manually.

## Repository layout

```text
ios-setup-skills/
├── SKILL.md                        # Main agent entrypoint
├── schema/
│   └── ios-setup.schema.json       # Draft 2020-12 JSON Schema for setups
├── adapters/
│   ├── cua-driver.md               # Cua Driver macOS + iPhone Mirroring adapter
│   └── generic-computer-use.md     # Driver-agnostic computer-use contract
├── workflows/
│   ├── run-preset.md               # Deterministic execution & verification loop
│   └── capture-skill.md            # Inspect an iPhone setup & emit a shareable skill
├── presets/
│   ├── minimal-home/
│   ├── digital-health/
│   └── calm-notifications/
├── scripts/
│   └── validate_setup.py           # Zero-dependency validator & safety checker
└── tests/
    └── test_validate_setup.py      # Unit tests for valid, invalid, and unsafe manifests
```

## Roadmap

- Record anonymized example trajectories across iOS 18 / 26 Settings layouts to tighten label aliases.
- Evaluate the offline gallery and Studio with documented usability checks before considering any hosted gallery.

## License

[MIT](LICENSE)
