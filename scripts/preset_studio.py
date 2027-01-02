from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from pathlib import Path

from studio_bundle import build_bundle, bundle_summary, import_bundle, load_bundle, valid_slug, verify_bytes
from studio_compare import audit, compare, confirmations, identity, manual_steps, markdown_value, render_audit, render_diff
from studio_manifest import (
    MAX_PRESETS, PRESETS_DIR, SCHEMA_PATH, StudioError, apply_defaults, atomic_output,
    canonical_json, digest, discover, draft_copy, load_manifest, load_many, new_preset,
    read_json_bytes, read_regular, require_manifest, resolve_manifest, schema_document,
)
from studio_preview import render_preview
from validate_setup import ALLOWED_TOP_KEYS, VALID_CATEGORIES


def public_error(exc):
    if isinstance(exc, OSError):
        return f"Local file operation failed ({type(exc).__name__})"
    return str(exc)


def artifact_path(path, presets_dir):
    path = Path(path)
    resolved = path.resolve()
    if path.name.casefold() in ("setup.json", SCHEMA_PATH.name.casefold()):
        raise StudioError("An artifact must not replace a preset manifest or schema")
    if resolved.is_relative_to(Path(presets_dir).resolve()) or resolved.is_relative_to(SCHEMA_PATH.parent.resolve()):
        raise StudioError("Write review artifacts outside the preset and schema directories")
    return path


def emit(data, args, inputs=()):
    if not isinstance(data, bytes):
        data = canonical_json(data)
    if getattr(args, "output", None) is None:
        sys.stdout.buffer.write(data)
    else:
        atomic_output(artifact_path(args.output, args.presets_dir), data,
                      inputs=[*inputs, SCHEMA_PATH], force=args.force)


def add_output(parser):
    parser.add_argument("--output", type=Path, help="write a local artifact instead of stdout")
    parser.add_argument("--force", action="store_true", help="explicitly replace an existing output artifact, never an input")


def add_format(parser, default="json"):
    parser.add_argument("--format", choices=("json", "markdown"), default=default)
    add_output(parser)


def format_result(result, args, renderer):
    return renderer(result).encode("utf-8") if args.format == "markdown" else canonical_json(result)


def choose_many(args):
    return load_many(args.presets, args.presets_dir)


def validation_batch(args):
    try:
        paths = ([resolve_manifest(value, args.presets_dir) for value in args.presets]
                 if args.presets else discover(args.presets_dir))
        if len(paths) > MAX_PRESETS:
            raise StudioError(f"Select no more than {MAX_PRESETS} presets")
    except (OSError, ValueError) as exc:
        return {"valid": False, "presets": [], "summary": {"total": 0, "valid": 0, "invalid": 0},
                "error": public_error(exc), "execution": "no_presets_applied"}, []
    schema = schema_document()
    results = []
    for path in sorted(paths, key=lambda p: (p.parent.name if p.name == "setup.json" else p.name, str(p))):
        label = path.parent.name if path.name == "setup.json" else path.name
        try:
            manifest, _ = load_manifest(path, args.presets_dir, schema=schema)
            results.append({"input": label, "valid": True, "preset": identity(manifest), "errors": []})
        except (OSError, ValueError, TypeError, UnicodeError, RecursionError) as exc:
            results.append({"input": label, "valid": False, "errors": [public_error(exc)]})
    total = len(results)
    valid = sum(row["valid"] for row in results)
    return {"valid": total > 0 and valid == total, "presets": results,
            "summary": {"total": total, "valid": valid, "invalid": total - valid},
            "execution": "no_presets_applied"}, paths


def plan(manifest):
    return {"format_version": 1, "preset": identity(manifest), "summary": manifest["summary"],
            "safety": manifest["safety"], "driver_requirements": manifest["driver_requirements"],
            "parameters": manifest["parameters"], "steps": manifest["steps"],
            "confirmation_gates": confirmations(manifest), "manual_steps": manual_steps(manifest),
            "execution": "review_only_no_changes_applied"}


def plan_markdown(report):
    lines = ["# Preset Studio inspection plan", "", "Review only. No preset was applied.", "",
             "Preset: " + markdown_value(report["preset"]), "", "## Safety",
             markdown_value(report["safety"]), "", "## Driver requirements", markdown_value(report["driver_requirements"]),
             "", "## Parameters", markdown_value(report["parameters"]), "", "## Ordered steps"]
    for index, step in enumerate(report["steps"], 1):
        lines.append(f"{index}. " + markdown_value(step))
    lines.extend(["", "## Explicit confirmation gates"])
    lines.extend("- " + markdown_value(entry) for entry in report["confirmation_gates"])
    if not report["confirmation_gates"]:
        lines.append("None listed. Preflight and hard stops still apply.")
    lines += ["", "Manual/user steps: " + markdown_value(report["manual_steps"]),
              "", "Human approval must be obtained during the separate execution workflow.", ""]
    return "\n".join(lines)


def write_directory(destination, contents):
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise StudioError("Output directory already exists; use a new directory")
    if not destination.parent.is_dir():
        raise StudioError("Output parent directory does not exist")
    if not contents or any(Path(name).name != name or name in (".", "..", "") for name in contents):
        raise StudioError("Invalid output member name")
    destination.mkdir()
    written = []
    try:
        for name, data in sorted(contents.items()):
            path = atomic_output(destination / name, data)
            info = path.lstat()
            written.append((path, info.st_ino, info.st_dev))
    except (OSError, ValueError) as exc:
        failed = False
        for path, inode, device in reversed(written):
            try:
                info = path.lstat()
                if (info.st_ino, info.st_dev) == (inode, device):
                    path.unlink()
                else:
                    failed = True
            except OSError:
                failed = True
        try:
            destination.rmdir()
        except OSError:
            failed = True
        suffix = "; inspect the output directory because cleanup failed" if failed else "; no artifacts retained"
        raise StudioError("Could not write the complete output" + suffix) from exc


def write_draft(manifest, destination):
    preset_id = manifest["id"]
    destination = Path(destination)
    if not valid_slug(preset_id) or destination.name != preset_id:
        raise StudioError("New draft folder name must equal its lowercase-kebab-case preset id")
    payload = canonical_json(require_manifest(manifest, expected_id=destination.name))
    if len(payload) > 1024 * 1024:
        raise StudioError("Draft manifest exceeds the size limit")
    readme = ("# Preset draft\n\n" + markdown_value(manifest["title"]) + "\n\n"
              + "## What it changes\n\n" + markdown_value(manifest["summary"]) + "\n\n"
              + "This is an offline manifest draft; Studio has applied no settings.\n\n"
              + "## Default parameters\n\n" + markdown_value(manifest["parameters"]) + "\n\n"
              + "## Device test status\n\nNot tested on a physical iPhone or iPhone Mirroring session.\n\n"
              + "## Rollback\n\nRestore only changes explicitly made and verified in a reviewed execution. "
              + "Review each manifest rollback instruction and the separate execution workflow.\n\n"
              + "Redact personal information before sharing; validate setup.json and obtain human confirmations separately.\n").encode("utf-8")
    write_directory(destination, {"setup.json": payload, "README.md": readme})


def revision(manifest, patch_path, overrides):
    patch = read_json_bytes(read_regular(patch_path))
    allowed = ALLOWED_TOP_KEYS - {"id", "schema_version"}
    if not isinstance(patch, dict) or set(patch) - allowed:
        raise StudioError("Revision must be an object of allowed manifest fields, excluding id and schema_version")
    result = copy.deepcopy(manifest)
    result.update(patch)
    return apply_defaults(result, overrides)


def workflow(rows, include_readme):
    manifests = [manifest for manifest, _ in rows]
    analysis = audit(manifests)
    validation = {"valid": True, "summary": {"total": len(rows), "valid": len(rows), "invalid": 0},
                  "presets": [{"preset": identity(manifest), "valid": True} for manifest in manifests],
                  "execution": "no_presets_applied"}
    artifacts = {"validation.json": canonical_json(validation),
                 "audit.json": canonical_json(analysis), "audit.md": render_audit(analysis).encode("utf-8"),
                 "presets.zip": build_bundle(rows, include_readme=include_readme),
                 "preview.html": render_preview(manifests)}
    artifacts["review.json"] = canonical_json({
        "format_version": 1, "execution": "review_only_no_changes_applied",
        "artifacts": [{"name": name, "bytes": len(data), "sha256": digest(data)}
                      for name, data in sorted(artifacts.items())],
    })
    return artifacts


def build_parser():
    parser = argparse.ArgumentParser(description="Offline Preset Studio. Review and edit files only; never apply presets.",
                                     allow_abbrev=False)
    parser.add_argument("--presets-dir", type=Path, default=PRESETS_DIR, help="preset collection directory")
    commands = parser.add_subparsers(dest="command", required=True)

    listing = commands.add_parser("list", help="list validated presets", allow_abbrev=False)
    listing.add_argument("presets", nargs="*")
    add_output(listing)
    validation = commands.add_parser("validate", help="validate a batch against the schema and safety contract", allow_abbrev=False)
    validation.add_argument("presets", nargs="*")
    add_output(validation)
    inspection = commands.add_parser("inspect", aliases=["plan"], help="inspect a validated plan", allow_abbrev=False)
    inspection.add_argument("preset")
    add_format(inspection)

    create = commands.add_parser("create", help="create a new preflight-only preset draft", allow_abbrev=False)
    create.add_argument("id")
    create.add_argument("--title", required=True)
    create.add_argument("--summary", required=True)
    create.add_argument("--category", choices=sorted(VALID_CATEGORIES), default="custom")
    create.add_argument("--ios-version", action="append")
    create.add_argument("--output-dir", type=Path, required=True)
    for name in ("fork", "edit", "revise"):
        draft = commands.add_parser(name, help=f"{name.capitalize()} a validated draft without overwriting the source", allow_abbrev=False)
        draft.add_argument("preset")
        if name == "fork":
            draft.add_argument("id")
        if name == "revise":
            draft.add_argument("--patch", type=Path, required=True, help="JSON object of replacement manifest fields")
        else:
            draft.add_argument("--title")
            draft.add_argument("--version")
        draft.add_argument("--set", action="append", default=[], metavar="NAME=JSON", help="replace a defined typed parameter default")
        draft.add_argument("--output-dir", type=Path, required=True)

    difference = commands.add_parser("diff", help="compare two validated manifests", allow_abbrev=False)
    difference.add_argument("before")
    difference.add_argument("after")
    add_format(difference)
    batch = commands.add_parser("audit", help="compare every selected pair", allow_abbrev=False)
    batch.add_argument("presets", nargs="*")
    add_format(batch)

    bundles = commands.add_parser("bundle", help="create, verify or safely import deterministic ZIP bundles", allow_abbrev=False)
    actions = bundles.add_subparsers(dest="bundle_command", required=True)
    pack = actions.add_parser("create", allow_abbrev=False)
    pack.add_argument("presets", nargs="*")
    pack.add_argument("--include-readme", action="store_true", help="explicitly include paired README.md files")
    pack.add_argument("--output", type=Path, required=True)
    pack.add_argument("--force", action="store_true")
    verify = actions.add_parser("verify", allow_abbrev=False)
    verify.add_argument("archive", type=Path)
    add_output(verify)
    unpack = actions.add_parser("import", allow_abbrev=False)
    unpack.add_argument("archive", type=Path)
    unpack.add_argument("--destination", type=Path, required=True)
    unpack.add_argument("--dry-run", action="store_true")

    preview = commands.add_parser("preview", help="generate an interactive, self-contained HTML review", allow_abbrev=False)
    preview.add_argument("presets", nargs="*")
    preview.add_argument("--output", type=Path, required=True)
    preview.add_argument("--force", action="store_true")
    review = commands.add_parser("review", help="validate, audit, bundle and preview a selected collection", allow_abbrev=False)
    review.add_argument("presets", nargs="*")
    review.add_argument("--include-readme", action="store_true")
    review.add_argument("--output-dir", type=Path, required=True)
    return parser


def run(args):
    command = args.command
    if getattr(args, "force", False) and getattr(args, "output", None) is None:
        raise StudioError("--force needs an explicit --output")
    if command == "validate":
        result, paths = validation_batch(args)
        emit(result, args, paths)
        return 0 if result["valid"] else 1
    if command == "list":
        rows = choose_many(args)
        result = {"presets": [{**identity(manifest), "category": manifest["category"],
                               "steps": len(manifest["steps"]), "confirmation_gates": len(confirmations(manifest))}
                              for manifest, _ in rows], "execution": "no_presets_applied"}
        emit(result, args, [path for _, path in rows])
    elif command in ("inspect", "plan"):
        manifest, path = load_manifest(args.preset, args.presets_dir)
        emit(format_result(plan(manifest), args, plan_markdown), args, [path])
    elif command == "create":
        manifest = new_preset(args.id, args.title, args.summary, args.category, args.ios_version)
        write_draft(manifest, args.output_dir)
        print(f"Created validated draft: {manifest['id']} (no preset applied)")
    elif command in ("fork", "edit", "revise"):
        manifest, source = load_manifest(args.preset, args.presets_dir)
        if args.output_dir.resolve() == source.parent.resolve():
            raise StudioError("Draft output cannot overwrite the source preset")
        if command == "revise":
            result = revision(manifest, args.patch, args.set)
        else:
            if command == "fork" and args.id == manifest["id"]:
                raise StudioError("A fork must have a new preset id")
            result = draft_copy(manifest, preset_id=getattr(args, "id", None),
                                title=args.title, version=args.version, overrides=args.set)
        write_draft(result, args.output_dir)
        print(f"Created validated draft: {result['id']} (source unchanged; no preset applied)")
    elif command == "diff":
        left, before = load_manifest(args.before, args.presets_dir)
        right, after = load_manifest(args.after, args.presets_dir)
        emit(format_result(compare(left, right), args, render_diff), args, [before, after])
    elif command == "audit":
        rows = choose_many(args)
        emit(format_result(audit([manifest for manifest, _ in rows]), args, render_audit), args, [path for _, path in rows])
    elif command == "bundle":
        if args.bundle_command == "create":
            rows = choose_many(args)
            archive = build_bundle(rows, include_readme=args.include_readme)
            inputs = [path for _, path in rows]
            if args.include_readme:
                inputs += [path.parent / "README.md" for _, path in rows]
            emit(archive, args, inputs)
        elif args.bundle_command == "verify":
            emit(bundle_summary(load_bundle(args.archive)), args, [args.archive])
        else:
            verified = load_bundle(args.archive)
            result = import_bundle(verified, args.destination, dry_run=args.dry_run)
            sys.stdout.buffer.write(canonical_json(result))
            return 1 if result["conflicts"] else 0
    elif command == "preview":
        rows = choose_many(args)
        emit(render_preview([manifest for manifest, _ in rows]), args, [path for _, path in rows])
    elif command == "review":
        rows = choose_many(args)
        artifact_path(args.output_dir, args.presets_dir)
        artifacts = workflow(rows, args.include_readme)
        write_directory(args.output_dir, artifacts)
        print(f"Prepared {len(artifacts)} offline review artifacts (no presets applied)")
    else:
        raise StudioError("Unknown command")
    return 0


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        print("Error: " + public_error(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
