#!/usr/bin/env python3
"""Build the offline preset gallery; run: python3 scripts/build_gallery.py."""

import argparse
import json
import sys
from html import escape
from pathlib import Path

from validate_setup import validate_manifest

ROOT = Path(__file__).resolve().parents[1]

STYLE = """
:root { font: 100%/1.55 system-ui, sans-serif; color: #232722; background: #f7f7f2; }
body { max-width: 54rem; margin: auto; padding: 1.5rem; overflow-wrap: anywhere; }
h1, h2, h3 { line-height: 1.2; }
article { margin: 1rem 0; padding: 1.25rem; background: white; border: 1px solid #b6bdb2; }
article h2 { margin-top: 0; }
label { display: inline-block; margin: 0 1rem .5rem 0; }
select, input { font: inherit; max-width: 100%; }
summary { cursor: pointer; font-weight: 650; }
dt { font-weight: 650; }
dd { margin: 0 0 .5rem; }
li { margin-bottom: 1rem; }
.badge { padding: .1rem .4rem; color: #472f09; background: #ffe5ad; border-radius: .25rem; }
:focus-visible { outline: 3px solid #275a46; outline-offset: 3px; }
"""
SCRIPT = """
const controls = document.querySelector('#filters');
const category = document.querySelector('#category');
const search = document.querySelector('#search');
const status = document.querySelector('#results');
const presets = Array.from(document.querySelectorAll('article[data-category]'));
function filterPresets() {
  const query = search.value.trim().toLowerCase();
  let count = 0;
  for (const preset of presets) {
    const matches = (!category.value || preset.dataset.category === category.value) &&
                    preset.textContent.toLowerCase().includes(query);
    preset.hidden = !matches;
    if (matches) count++;
  }
  status.textContent = count ? 'Showing ' + count + ' of ' + presets.length : 'No matching presets.';
}
category.addEventListener('change', filterPresets);
search.addEventListener('input', filterPresets);
controls.hidden = false;
filterPresets();
"""


def display(value):
    """Escape all manifest values at the boundary, including nested defaults."""
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return escape(value, quote=True)


def render_step(step):
    flags = []
    if step["requires_confirmation"]:
        flags.append('<strong class="badge">Requires confirmation</strong>')
    if step["action"] == "manual_step":
        flags.append('<strong class="badge">Manual step</strong>')
    target = step["target"]
    path = " › ".join(target["navigation_path"])
    lines = [
        f'<li><strong>{display(step["title"])}</strong> {" ".join(flags)}',
        f'<p>{display(step["phase"])} · {display(step["action"])} · {display(step["risk"])}</p>',
        f'<p>Target: {display(target["app"])} · {display(path)}</p>',
        f'<p>Verify: {display(step["verify"]["assertion"])}</p>',
        f'<p>Rollback: {display(step["rollback"])}</p>',
    ]
    if step.get("notes"):
        lines.append(f'<p>Note: {display(step["notes"])}</p>')
    return "\n".join(lines) + "</li>"


def render_preset(preset):
    flags = "\n".join(
        f"<dt>{display(name)}</dt><dd>{display(value)}</dd>"
        for name, value in sorted(preset["safety"].items())
    )
    parameters = "\n".join(
        f'<dt>{display(name)} ({display(spec["type"])})</dt>'
        f'<dd>{display(spec["description"])} Default: <code>{display(spec["default"])}</code></dd>'
        for name, spec in sorted(preset["parameters"].items())
    )
    steps = "\n".join(render_step(step) for step in preset["steps"])
    return f"""<article data-category="{display(preset["category"])}">
<h2>{display(preset["title"])}</h2>
<p><code>{display(preset["id"])}</code> · v{display(preset["version"])} · {display(preset["category"])}</p>
<p>{display(preset["summary"])}</p>
<p>iOS versions: {display(", ".join(preset["ios_versions"]))}</p>
<details><summary>Inspect setup</summary>
<h3>Safety flags</h3><dl>{flags}</dl>
<h3>Parameters</h3>{f'<dl>{parameters}</dl>' if parameters else '<p>No parameters.</p>'}
<h3>Steps</h3><ol>{steps}</ol>
</details></article>"""


def load_presets(directory):
    paths = sorted(directory.glob("*/setup.json"))
    if not paths:
        raise ValueError(f"No presets found under {directory}")
    presets, problems = [], []
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            errors = validate_manifest(data, source_path=path)
        except (OSError, ValueError, TypeError) as exc:
            errors = [str(exc)]
        if errors:
            problems.extend(f"{path}: {error}" for error in errors)
        else:
            presets.append(data)
    if problems:
        raise ValueError("\n".join(problems))
    return presets


def render_gallery(presets):
    options = "\n".join(
        f'<option value="{display(category)}">{display(category)}</option>'
        for category in sorted({p["category"] for p in presets})
    )
    cards = "\n".join(render_preset(p) for p in presets)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>iOS setup gallery</title><style>{STYLE}</style></head>
<body><main><h1>iOS setup gallery</h1>
<p>Browse shared presets and inspect the steps before making changes. This gallery does not run them.</p>
<div id="filters" hidden>
<label>Category <select id="category"><option value="">All categories</option>{options}</select></label>
<label>Search presets <input id="search" type="search"></label>
<p id="results" role="status"></p></div>
{cards}
</main><script>{SCRIPT}</script></body></html>
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--presets-dir", type=Path, default=ROOT / "presets")
    parser.add_argument("--output", type=Path, default=ROOT / "gallery" / "index.html")
    args = parser.parse_args(argv)
    try:
        page = render_gallery(load_presets(args.presets_dir))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(page.encode("utf-8"))
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
