# iOS Setup Skills
*Visual field guide · [Open the offline HTML](index.html) · Source revision `4dfb36d7a7231027ebb43904f8d1928aea9bc397`*

The library pairs a machine-readable plan (`setup.json`) with a preset README. A macOS host driver targets one iPhone Mirroring window; the agent grounds iOS controls in fresh pixels, acts within the plan and checks the observed result. It cannot infer success from a click. See [README.md](../../README.md), [SKILL.md](../../SKILL.md), the [host adapter](../../adapters/cua-driver.md), the [generic adapter](../../adapters/generic-computer-use.md) and [MIT license](../../LICENSE).

**Evidence boundary.** The schema, Python validator, workflows and three draft presets are present in source. The preset READMEs explicitly say physical end-to-end runs have not been benchmarked. Running a validator is not configuring or testing a phone. No phone session, simulator capture, or real app render is represented here.

## The two workflows

- **Apply:** [workflows/run-preset.md](../../workflows/run-preset.md) requires validation, a window check, parameter resolution and a preflight plan. Dry runs stop at preflight. For an applied run, confirm flagged steps, act once, re-observe and follow the mismatch rule. Stop at authentication.
- **Capture:** [workflows/capture-skill.md](../../workflows/capture-skill.md) keeps the phone read-only. Abstract settings into role categories, redact identifying details, delete scratch screenshots, write the manifest and README, then validate. Review with the user before sharing; see [CONTRIBUTING.md](../../CONTRIBUTING.md).

**Visual:** [Apply vs. capture PNG](renders/diagram-pipeline.png) · [editable SVG](renders/diagram-pipeline.svg).

## One manifest step

The [schema](../../schema/ios-setup.schema.json) ties the target and action to an expected state, verification, mismatch response and rollback. In [Calm Notifications](../../presets/calm-notifications/setup.json), `set-show-previews` selects *When Unlocked*. The visual check is the adjacent checkmark, the mismatch policy is `retry_once`, and rollback restores the previous choice.

**Visual:** [Step anatomy PNG](renders/diagram-schema.png) · [editable SVG](renders/diagram-schema.svg).

## Preset catalog

| Draft preset | Planned changes | Undo |
| --- | --- | --- |
| Calm Notifications · 6 ordered steps · [manifest](../../presets/calm-notifications/setup.json) / [notes](../../presets/calm-notifications/README.md) | Hide previews until unlocked; batch non-urgent alerts, with a user decision on apps. | Restore Show Previews; turn off Scheduled Summary. |
| Digital Health Reset · 9 ordered steps · [manifest](../../presets/digital-health/setup.json) / [notes](../../presets/digital-health/README.md) | Grayscale with confirmation, Reduce Motion and a manual Downtime step. | Restore display choices and moved icons; adjust or disable Downtime. |
| Minimal Home Screen · 8 ordered steps · [manifest](../../presets/minimal-home/setup.json) / [notes](../../presets/minimal-home/README.md) | Route new downloads to the App Library; remove approved icons without deleting their apps. | Restore download destination and return icons from the App Library. |

All three are v0.1.0, with deletion off, a window preflight and a final checkpoint. Counts include verification steps. [Catalog concept PNG](renders/diagram-catalog.png) · [editable SVG](renders/diagram-catalog.svg).

## Output and limits

The [validator](../../scripts/validate_setup.py) accepts paths or `--all`; its [tests](../../tests/test_validate_setup.py) cover malformed or unsafe manifests as well as the bundled examples. The [run workflow](../../workflows/run-preset.md) defines `verified`, `already_set`, `skipped`, `blocked` and `failed` step outcomes. An `OK` line from the validator reports none of those phone outcomes. [CLI and report outline PNG](renders/diagram-output.png) · [editable SVG](renders/diagram-output.svg).

**Risks and gaps:** iOS labels vary. OCR needs a fresh observation, not saved coordinates. A paused or locked session needs the user; sensitive areas are off-limits. Read-only capture still requires redaction. See [SKILL.md](../../SKILL.md), [run workflow](../../workflows/run-preset.md) and [capture workflow](../../workflows/capture-skill.md).

**Next three milestones**, as proposed in the [README roadmap](../../README.md#roadmap), not shipped functionality at this revision:

1. Record anonymized iOS 18 / 26 Settings trajectories to check label aliases.
2. Add an optional report exporter for changed, skipped, blocked and manual steps.
3. Generate a static gallery from validated manifests.

## Render provenance

**CONCEPT / ARCHITECTURE DIAGRAM (from source):** all four SVGs and their PNG counterparts. The CLI illustration shows the supported command and output format; it does not represent a physical run. The report and catalog are static illustrations, not shipped generator output. **REAL APP RENDER:** none.

[Desktop-width brief](renders/brief-desktop.png) · [Mobile-width brief](renders/brief-mobile.png). These are offline document renders of the HTML brief using PyMuPDF Story, not browser screenshots or captures of iPhone Mirroring. The document renderer reflows the same content at two widths; it does not reproduce all browser CSS. The diagram PNGs were rasterized from the standalone SVGs with librsvg and Cairo. Browser layout, assistive technology and physical device behavior have not been tested.
