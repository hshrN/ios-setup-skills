# Preset Studio

Preset Studio is an offline file authoring and review tool. It does not connect to a phone, mirror a window, capture screenshots, execute a preset, approve a step, or change an account or device setting. Python 3.9+ is sufficient; no other Python packages or runtime network connection are required. The existing validator, gallery and run-log reporter continue to work unchanged.

## Inspect and validate

Run from the repository root. A preset argument can be a bundled slug, a local manifest path, or a preset directory. Use the global `--presets-dir` option **before** the subcommand to choose an alternate local collection.

```bash
python3 scripts/preset_studio.py list
python3 scripts/preset_studio.py validate
python3 scripts/preset_studio.py validate digital-health calm-notifications
python3 scripts/preset_studio.py inspect digital-health --format markdown
python3 scripts/preset_studio.py --presets-dir alternate-presets list
```

Validation reads the actual repository JSON schema and uses the existing `validate_manifest` safety checks. The internal schema evaluator supports exactly the local schema's keyword subset; unsupported keywords and non-local references fail closed. It does not claim to implement arbitrary Draft 2020-12 schemas. Invalid UTF-8, duplicate object members, non-finite values, excessive nesting and oversized JSON are refused. A batch reports valid and invalid entries and returns nonzero if any fail, or if no manifests are found. A valid manifest is not proof that a driver can execute a step correctly.

## Author a draft without changing the source

```bash
python3 scripts/preset_studio.py create sample-draft --title "Sample reading setup" --summary "A local review-only preset draft." --output-dir sample-draft
python3 scripts/preset_studio.py fork digital-health sample-fork --set 'enable_grayscale=false' --output-dir sample-fork
python3 scripts/preset_studio.py edit sample-fork --title "Review revised defaults" --output-dir drafts/sample-fork
```

Create the parent directory `drafts` first if you use the last example. The output folder must be new and match the manifest ID. Each draft contains a validated `setup.json` and a generated, explicitly untested README. Scaffolds contain only a read-only preflight step. A fork requires a new ID; an edit retains the ID and writes a separate copy. `--set NAME=JSON` accepts a defined parameter default with its existing declared type, not an arbitrary action.

For a more substantial revision, create a local JSON object of replacement top-level fields (for example `{"summary":"An updated description for review."}`) and use:

```bash
python3 scripts/preset_studio.py revise digital-health --patch changes.json --output-dir drafts/digital-health
```

A revision replaces specified fields rather than implicitly merging nested values or combining ordered steps. It may include a complete reviewed steps array, parameter definitions, or safety object; the unchanged manifest ID and schema contract are enforced, and prohibited safety or confirmation changes are rejected. Review the resulting draft with `diff` before sharing. Strip personal or identifying values before any export; a schema cannot reliably detect every kind of private data.

## Compare and audit

```bash
python3 scripts/preset_studio.py diff digital-health calm-notifications --format markdown
python3 scripts/preset_studio.py diff digital-health drafts/digital-health --output review-diff.json
python3 scripts/preset_studio.py audit --format markdown --output audit.md
```

Differences align steps by stable ID; changes to reading order are separately visible. Nested object fields use JSON Pointer paths. Lists are compared in order. Metadata changes are distinguished from changes affecting safety, parameters and execution contracts. Unknown classifications are manual-review items, never clearance. Reports show original and target confirmation gates based on actual risk, confirmation flags and ask-user actions; a removed gate remains visible in the original plan. The audit compares every unique selected pair and totals changes deterministically.

## Bundle, verify, and import

```bash
python3 scripts/preset_studio.py bundle create digital-health calm-notifications --output presets.zip
python3 scripts/preset_studio.py bundle verify presets.zip
python3 scripts/preset_studio.py bundle import presets.zip --destination imported-presets --dry-run
python3 scripts/preset_studio.py bundle import presets.zip --destination imported-presets
```

The ZIP uses a versioned `bundle.json` file index and canonical manifest bytes, sorted paths, fixed timestamps and permissions, and stored compression. Optional `--include-readme` explicitly includes the paired UTF-8 README; other files are never included. Inspect your content before sharing. The verifier checks declared SHA-256 hashes and byte sizes, validates every manifest against both schema and existing safety rules, checks filename IDs, and rejects unexpected entries, duplicate paths, traversal, links, special files, encrypted/unsupported archives, inconsistent indexes, CRC errors and excessive size or compression ratios. It never extracts by archive-supplied path.

Import is all-or-nothing for ordinary reported local errors: all contents are verified before writes, existing preset IDs (including symlinks) are conflicts, and new directories are created without overwriting. Even a dry run writes nothing. The import writes local preset files only. There is deliberately no overwrite option for imported preset folders; fork or revise a separate draft. An interrupted process or filesystem failure during cleanup may need manual inspection; a multi-folder filesystem update is not crash-atomic.

## Interactive preview and one-command review

```bash
python3 scripts/preset_studio.py preview --output preview.html
python3 scripts/preset_studio.py review --output-dir studio-review
```

A review generates six local artifacts: `validation.json`, `audit.json`, `audit.md`, `presets.zip`, `preview.html`, and `review.json` with exact artifact SHA-256 hashes and lengths. The generated HTML is self-contained, has no external resources or network APIs, escapes manifest content, and uses hash-restricted scripts and styles. Search, category and confirmation-gate filters work locally, along with a directional comparison of the selected presets. All preset details are still readable with JavaScript disabled. Filters and comparisons do not alter manifests or grant confirmation.

Use an explicit new output directory for the review. Individual artifact commands use stdout unless they specify or require `--output`; they refuse existing files unless `--force` is explicitly set, never replace an input or the schema, and keep report outputs outside the preset and schema directories. Review and preview accept up to twelve selected presets to bound client-side comparison size; validation, audit and ZIP accept up to one hundred. Individual manifest and README files are limited to 1 MiB, ZIP data to 64 MiB, preview output to 16 MiB. Repeated builds of the same selected manifests produce identical artifacts; there are no generated timestamps or absolute source paths in receipts.

## Verification

```bash
python3 scripts/validate_setup.py --all
python3 -m unittest discover -s tests -v
git diff --check
```

These are portable file-level and offline checks. They are not a live iPhone test, and no physical-device outcomes are inferred. The actual execution workflow remains in [SKILL.md](../SKILL.md) and [run-preset.md](../workflows/run-preset.md); its preflight, hard stops, privacy, verification, rollback and human-confirmation requirements are unchanged.
