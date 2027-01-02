from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import stat
import tempfile
from pathlib import Path
from validate_setup import (
    ROOT, PRESETS_DIR, SLUG_RE,
    validate_manifest,
)

SCHEMA_PATH = ROOT / "schema" / "ios-setup.schema.json"
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_PRESETS = 100
MAX_JSON_DEPTH = 64
ANNOTATIONS = {"$schema", "$id", "$defs", "title", "description", "default"}
KEYWORDS = {"$ref", "type", "const", "enum", "required", "properties",
            "additionalProperties", "items", "minItems", "uniqueItems",
            "minLength", "maxLength", "pattern"}


class StudioError(ValueError):
    pass


def pairs_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise StudioError(f"Duplicate JSON object key: {key!r}")
        result[key] = value
    return result


def finite_number(value):
    result = float(value)
    if not math.isfinite(result):
        raise StudioError("Non-finite JSON number")
    return result


def reject_constant(value):
    raise StudioError(f"Invalid JSON constant: {value}")


def bounded_json(value, depth=0):
    if depth > MAX_JSON_DEPTH:
        raise StudioError("JSON nesting exceeds the studio limit")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise StudioError("JSON object keys must be strings")
            key.encode("utf-8")
            bounded_json(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            bounded_json(item, depth + 1)
    elif isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, float) and not math.isfinite(value):
        raise StudioError("Non-finite JSON number")


def read_json_bytes(data, *, limit=MAX_MANIFEST_BYTES):
    if len(data) > limit:
        raise StudioError(f"JSON exceeds {limit} bytes")
    try:
        result = json.loads(data.decode("utf-8"), object_pairs_hook=pairs_object,
                            parse_float=finite_number, parse_constant=reject_constant)
        bounded_json(result)
        return result
    except (UnicodeError, json.JSONDecodeError, RecursionError, OverflowError) as exc:
        raise StudioError(f"Invalid UTF-8 JSON: {exc}") from exc


def canonical_json(value):
    bounded_json(value)
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
            + "\n").encode("utf-8")


def json_equal(a, b):
    return canonical_json(a) == canonical_json(b)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_regular(path, *, limit=MAX_MANIFEST_BYTES):
    path = Path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise StudioError(f"Expected a regular, non-symlink file: {path.name}")
    if info.st_size > limit:
        raise StudioError(f"File exceeds {limit} bytes: {path.name}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        current = os.fstat(fd)
        if not stat.S_ISREG(current.st_mode) or (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
            raise StudioError("File changed while opening")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(limit + 1)
        if len(data) > limit:
            raise StudioError(f"File exceeds {limit} bytes")
        return data
    finally:
        os.close(fd)


def pointer(parts):
    return "/" + "/".join(str(p).replace("~", "~0").replace("/", "~1") for p in parts) if parts else "/"


def schema_errors(value, schema, *, root=None, parts=(), ref_stack=()):
    if not isinstance(schema, dict):
        raise StudioError("Unsupported schema node")
    root = schema if root is None else root
    unexpected = set(schema) - KEYWORDS - ANNOTATIONS
    if unexpected:
        raise StudioError("Unsupported schema keywords: " + ", ".join(sorted(unexpected)))
    location = pointer(parts)
    errors = []
    if "$ref" in schema:
        ref = schema["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/$defs/") or ref in ref_stack:
            raise StudioError("Only non-recursive local schema definitions are supported")
        target = root.get("$defs", {}).get(ref[len("#/$defs/"):])
        if target is None:
            raise StudioError("Missing local schema definition")
        errors.extend(schema_errors(value, target, root=root, parts=parts, ref_stack=ref_stack + (ref,)))
    type_name = schema.get("type")
    kinds = {"object": dict, "array": list, "string": str, "boolean": bool,
             "integer": int, "null": type(None), "number": (int, float)}
    if type_name is not None:
        if not isinstance(type_name, str) or type_name not in kinds:
            raise StudioError("Unsupported schema type")
        correct = isinstance(value, kinds[type_name])
        if type_name in ("integer", "number") and isinstance(value, bool):
            correct = False
        if not correct:
            return errors + [f"{location}: expected {type_name}"]
    if "const" in schema and not json_equal(value, schema["const"]):
        errors.append(f"{location}: value differs from schema constant")
    if "enum" in schema and not any(json_equal(value, item) for item in schema["enum"]):
        errors.append(f"{location}: value is not a schema enum member")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for key in sorted(set(schema.get("required", [])) - value.keys()):
            errors.append(f"{pointer(parts + (key,))}: required")
        for key, item in sorted(value.items()):
            if key in properties:
                child = properties[key]
            else:
                child = schema.get("additionalProperties", True)
            if child is False:
                errors.append(f"{pointer(parts + (key,))}: unexpected property")
            elif isinstance(child, dict):
                errors.extend(schema_errors(item, child, root=root, parts=parts + (key,), ref_stack=ref_stack))
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{location}: not enough items")
        if schema.get("uniqueItems"):
            seen = set()
            for item in value:
                encoded = canonical_json(item)
                if encoded in seen:
                    errors.append(f"{location}: duplicate item")
                    break
                seen.add(encoded)
        if "items" in schema:
            for index, item in enumerate(value):
                errors.extend(schema_errors(item, schema["items"], root=root,
                                            parts=parts + (index,), ref_stack=ref_stack))
    elif isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", len(value)):
            errors.append(f"{location}: string length outside schema bounds")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            errors.append(f"{location}: string does not match schema pattern")
    return errors


def schema_document(path=None):
    return read_json_bytes(read_regular(SCHEMA_PATH if path is None else path))


def validate(data, *, expected_id=None, schema=None):
    try:
        bounded_json(data)
        errors = list(validate_manifest(data))
        errors += schema_errors(data, schema_document() if schema is None else schema)
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, StudioError):
            raise
        raise StudioError(f"Invalid manifest structure: {exc}") from exc
    if isinstance(data, dict):
        preset_id = data.get("id")
        if isinstance(preset_id, str) and SLUG_RE.fullmatch(preset_id) is None:
            errors.append("id must be exactly lowercase kebab-case")
        if expected_id is not None and preset_id != expected_id:
            errors.append("Manifest id does not match its preset folder")
        for index, step in enumerate(data.get("steps", []) if isinstance(data.get("steps"), list) else []):
            if isinstance(step, dict) and isinstance(step.get("id"), str) and SLUG_RE.fullmatch(step["id"]) is None:
                errors.append(f"steps[{index}].id must be exactly lowercase kebab-case")
    return errors


def require_manifest(data, *, expected_id=None, schema=None):
    errors = validate(data, expected_id=expected_id, schema=schema)
    if errors:
        raise StudioError("Invalid preset:\n  " + "\n  ".join(errors))
    return data


def resolve_manifest(value, presets_dir=PRESETS_DIR):
    path = Path(value)
    if path.is_dir():
        path = path / "setup.json"
    elif not path.exists() and isinstance(value, str) and SLUG_RE.fullmatch(value):
        path = Path(presets_dir) / value / "setup.json"
    return path


def discover(presets_dir=PRESETS_DIR):
    directory = Path(presets_dir)
    if not directory.is_dir():
        raise StudioError("Preset directory does not exist")
    paths = sorted(directory.glob("*/setup.json"))
    if not paths:
        raise StudioError("No preset manifests found")
    if len(paths) > MAX_PRESETS:
        raise StudioError(f"Too many presets (maximum {MAX_PRESETS})")
    return paths


def load_manifest(value, presets_dir=PRESETS_DIR, *, schema=None):
    path = resolve_manifest(value, presets_dir)
    expected = path.parent.name if path.name == "setup.json" else None
    data = read_json_bytes(read_regular(path))
    return require_manifest(data, expected_id=expected, schema=schema), path


def load_many(values, presets_dir=PRESETS_DIR):
    paths = [resolve_manifest(value, presets_dir) for value in values] if values else discover(presets_dir)
    if not paths or len(paths) > MAX_PRESETS:
        raise StudioError(f"Select 1 to {MAX_PRESETS} manifests")
    schema = schema_document()
    result = [load_manifest(path, presets_dir, schema=schema) for path in paths]
    return sorted(result, key=lambda row: (row[0]["id"], row[0]["version"], digest(canonical_json(row[0]))))


def guard_output(path, inputs=(), *, force=False):
    path = Path(path)
    if path.is_symlink():
        raise StudioError("Refusing a symlink output")
    resolved = path.resolve()
    for source in inputs:
        source = Path(source)
        if resolved == source.resolve() or (path.exists() and source.exists() and path.samefile(source)):
            raise StudioError("Output cannot overwrite an input")
    if path.exists() and (not path.is_file() or not force):
        raise StudioError("Output already exists; choose another path or explicitly use --force")
    if not path.parent.is_dir():
        raise StudioError("Output parent directory does not exist")
    return path


def atomic_output(path, data, *, inputs=(), force=False):
    path = guard_output(path, inputs, force=force)
    fd, temporary = tempfile.mkstemp(prefix=".studio-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if force:
            guard_output(path, inputs, force=True)
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
        return path
    except FileExistsError as exc:
        raise StudioError("Output appeared while writing; nothing was overwritten") from exc
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def new_preset(preset_id, title, summary, category="custom", ios_versions=None):
    data = {
        "schema_version": "1.0",
        "id": preset_id,
        "title": title,
        "version": "0.1.0",
        "category": category,
        "platform": {"target_os": "ios", "host_os": "macos", "bridge": "iphone-mirroring"},
        "ios_versions": ios_versions or ["18"],
        "summary": summary,
        "safety": {"allow_app_deletion": False, "default_app_cleanup": "none",
                   "requires_preflight_plan": True, "stop_on_auth_prompt": True, "privacy_redacted": True},
        "driver_requirements": {"recommended": "visual computer-use driver",
                                "capabilities": ["window_targeting", "screenshot", "ocr_or_vision"],
                                "ios_ax_tree_expected": False},
        "parameters": {},
        "steps": [{
            "id": "preflight-mirror-window", "title": "Review the exact Mirroring window",
            "phase": "preflight", "risk": "read_only", "requires_confirmation": False,
            "target": {"surface": "host_macos", "app": "iPhone Mirroring", "navigation_path": []},
            "action": "verify_window", "params": {},
            "expected_state": {"kind": "window_visible", "value": "One live iPhone Mirroring window"},
            "verify": {"method": "window_check", "assertion": "Confirm the exact Mirroring window"},
            "on_mismatch": "abort", "rollback": "No change to roll back",
            "notes": "Draft preflight only. Add reviewed steps before use."
        }]
    }
    return require_manifest(data)


def apply_defaults(manifest, overrides):
    result = copy.deepcopy(manifest)
    seen = set()
    for item in overrides:
        name, separator, value = item.partition("=")
        if not separator or name not in result["parameters"] or name in seen:
            raise StudioError("Each --set must name one defined parameter exactly once (NAME=JSON)")
        seen.add(name)
        result["parameters"][name]["default"] = read_json_bytes(value.encode("utf-8"))
    return require_manifest(result)


def draft_copy(manifest, *, preset_id=None, title=None, version=None, overrides=()):
    result = copy.deepcopy(manifest)
    for key, value in (("id", preset_id), ("title", title), ("version", version)):
        if value is not None:
            result[key] = value
    return apply_defaults(result, overrides)
