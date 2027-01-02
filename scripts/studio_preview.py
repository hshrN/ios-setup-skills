from __future__ import annotations

import base64
import hashlib
import json
from html import escape

from studio_compare import confirmations, manual_steps, confirmed_compare
from studio_manifest import StudioError, canonical_json, digest, require_manifest

MAX_PREVIEW_PRESETS = 12
MAX_PREVIEW_BYTES = 16 * 1024 * 1024

STYLE = """
:root { color-scheme: light dark; --bg:#f5f3ef; --surface:#fffdf9; --fg:#202a29;
 --muted:#566460; --border:#cbcfc5; --accent:#315f53; --warn:#553900; --warn-bg:#ffe7b1;
 font: 100%/1.55 system-ui,sans-serif; background:var(--bg); color:var(--fg); }
@media (prefers-color-scheme:dark) { :root { --bg:#171d1c; --surface:#232c29; --fg:#eef2ea;
 --muted:#b8c5bd; --border:#45534e; --accent:#9ed1bb; --warn:#ffe4a0; --warn-bg:#4e3b18; } }
* { box-sizing:border-box; }
[hidden] { display:none !important; }
body { margin:0; }
main { max-width:76rem; margin:auto; padding:clamp(1rem,4vw,3rem); }
header { margin-bottom:2rem; max-width:54rem; }
h1,h2,h3,h4 { line-height:1.2; }
h1 { font-size:clamp(2rem,5vw,3rem); margin:.35rem 0; font-weight:680; letter-spacing:-.035em; }
.eyebrow { color:var(--accent); font-weight:700; letter-spacing:.08em; text-transform:uppercase; font-size:.8rem; }
.notice { border-left:4px solid var(--accent); padding:.6rem 1rem; background:var(--surface); }
.panel,article { background:var(--surface); border:1px solid var(--border); border-radius:.9rem; padding:1.25rem; margin:1rem 0; }
.grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(21rem,100%),1fr)); gap:1rem; align-items:start; }
.grid article { margin:0; min-width:0; }
.controls { display:flex; flex-wrap:wrap; gap:1rem; align-items:end; }
label { display:grid; gap:.3rem; flex:1 1 10rem; font-weight:600; }
input,select,button { font:inherit; background:var(--surface); color:var(--fg); border:1px solid var(--border);
 padding:.45rem .65rem; border-radius:.45rem; min-height:2.75rem; max-width:100%; }
button { cursor:pointer; color:var(--accent); border-color:var(--accent); }
.badge { display:inline-block; border-radius:99rem; padding:.15rem .55rem; font-size:.76rem; font-weight:650;
 border:1px solid var(--border); color:var(--muted); margin:.15rem .25rem .15rem 0; }
.gate { background:var(--warn-bg); color:var(--warn); border-color:transparent; }
.muted,small { color:var(--muted); }
article h2 { margin:.4rem 0; overflow-wrap:anywhere; }
summary { cursor:pointer; padding:.5rem 0; font-weight:650; min-height:2.75rem; }
details { border-top:1px solid var(--border); margin:.5rem 0; }
ol { padding-left:1.5rem; }
li { margin:.6rem 0; }
dl { display:grid; grid-template-columns:minmax(6rem,1fr) 2fr; gap:.35rem .8rem; }
dt { font-weight:600; color:var(--muted); overflow-wrap:anywhere; }
dd { margin:0; overflow-wrap:anywhere; }
pre { white-space:pre-wrap; overflow-wrap:anywhere; font: .85rem/1.5 ui-monospace,monospace;
 background:var(--bg); border-radius:.45rem; padding:.6rem; margin:.4rem 0; }
:focus-visible { outline:3px solid var(--accent); outline-offset:3px; }
@media(max-width:30rem) { dl { display:block; } dd { margin:0 0 .65rem; } }
@media(prefers-reduced-motion:reduce) { * { scroll-behavior:auto; } }
"""

SCRIPT = """
"use strict";
const data = JSON.parse(document.getElementById("studio-data").textContent);
const cards = Array.from(document.querySelectorAll("article[data-category]"));
const search = document.getElementById("search");
const category = document.getElementById("category");
const gates = document.getElementById("gates");
const status = document.getElementById("filter-status");
const before = document.getElementById("before");
const after = document.getElementById("after");
const comparison = document.getElementById("comparison");
function filterCards() {
  const query = search.value.trim().toLowerCase();
  let count = 0;
  for (const card of cards) {
    const visible = (!category.value || card.dataset.category === category.value)
      && (!gates.checked || card.dataset.gated === "true")
      && (!query || card.textContent.toLowerCase().includes(query));
    card.hidden = !visible;
    if (visible) count++;
  }
  status.textContent = "Showing " + count + " of " + cards.length + " presets.";
}
function add(tag, value, parent) {
  const node = document.createElement(tag);
  node.textContent = value;
  parent.appendChild(node);
  return node;
}
function renderComparison() {
  comparison.replaceChildren();
  if (before.value === "" || after.value === "" || before.value === after.value) {
    add("p", "Choose two different presets to review the differences.", comparison);
    return;
  }
  const report = data.comparisons[before.value + ":" + after.value];
  if (!report) { add("p", "Comparison unavailable.", comparison); return; }
  const s = report.summary;
  add("p", s.total + " changes · " + s.safety_affecting + " safety-affecting · "
    + s.standard + " standard · " + s.manual_review + " manual review", comparison);
  add("h3", "Target confirmation gates", comparison);
  if (!report.after_confirmations.length) add("p", "None listed. Preflight and hard stops still apply.", comparison);
  for (const entry of report.after_confirmations) {
    add("p", entry.step_id + " — " + entry.title + " (" + entry.reasons.join(", ") + ")", comparison);
  }
  for (const change of report.changes) {
    const detail = document.createElement("details");
    comparison.appendChild(detail);
    add("summary", change.classification + " · " + change.change + " · " + change.path, detail);
    if (Object.prototype.hasOwnProperty.call(change, "before")) {
      add("strong", "Before", detail);
      add("pre", JSON.stringify(change.before, null, 2), detail);
    }
    if (Object.prototype.hasOwnProperty.call(change, "after")) {
      add("strong", "After", detail);
      add("pre", JSON.stringify(change.after, null, 2), detail);
    }
    if (change.affected_confirmation_ids.length) {
      add("p", "Re-review: " + change.affected_confirmation_ids.join(", "), detail);
    }
  }
  if (!report.changes.length) add("p", "No differences.", comparison);
}
search.addEventListener("input", filterCards);
category.addEventListener("change", filterCards);
gates.addEventListener("change", filterCards);
before.addEventListener("change", renderComparison);
after.addEventListener("change", renderComparison);
document.getElementById("reset").addEventListener("click", () => {
  search.value = ""; category.value = ""; gates.checked = false; filterCards();
});
document.getElementById("filters").hidden = false;
document.getElementById("compare-controls").hidden = false;
filterCards();
renderComparison();
"""


def display(value):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return escape(value, quote=True)


def pre(value):
    return "<pre>" + display(canonical_json(value).decode("utf-8").strip()) + "</pre>"


def badge(label, gated=False):
    return '<span class="badge' + (" gate" if gated else "") + '">' + display(label) + "</span>"


def render_step(step):
    gate = step["requires_confirmation"] or step["risk"] in ("requires_confirmation", "destructive") or step["action"] == "ask_user"
    flags = badge(step["risk"], gate) + badge(step["phase"])
    if gate:
        flags += badge("Human confirmation required", True)
    if step["action"] in ("manual_step", "ask_user"):
        flags += badge("Manual/user step", True)
    details = []
    for key, title in (
        ("target", "Target"), ("action", "Action"), ("params", "Parameters"),
        ("expected_state", "Expected state"), ("verify", "Verification"),
        ("on_mismatch", "On mismatch"), ("rollback", "Rollback"), ("parameter_ref", "Parameter reference"),
        ("notes", "Notes")
    ):
        if key in step:
            value = step[key]
            details.append("<dt>" + display(title) + "</dt><dd>" + (display(value) if isinstance(value, str) else pre(value)) + "</dd>")
    return ("<li><details><summary>" + display(step["title"]) + " " + flags
            + "</summary><p><code>" + display(step["id"]) + "</code></p><dl>"
            + "".join(details) + "</dl></details></li>")


def render_card(preset):
    confirmations_here = confirmations(preset)
    parameters = "".join(
        "<dt>" + display(name) + " · " + display(spec["type"]) + "</dt><dd>"
        + display(spec["description"]) + pre(spec["default"]) + "</dd>"
        for name, spec in sorted(preset["parameters"].items())
    )
    safety = "".join("<dt>" + display(key) + "</dt><dd>" + display(value) + "</dd>"
                     for key, value in sorted(preset["safety"].items()))
    steps = "".join(render_step(step) for step in preset["steps"])
    return (f'<article data-category="{display(preset["category"])}" data-gated="{str(bool(confirmations_here)).lower()}">'
            + badge(preset["category"]) + badge(f"{len(confirmations_here)} confirmation gates", bool(confirmations_here))
            + f'<h2>{display(preset["title"])}</h2><p class="muted">{display(preset["id"])} · v{display(preset["version"])}</p>'
            + f'<p>{display(preset["summary"])}</p><p>{len(preset["steps"])} steps · {len(manual_steps(preset))} manual/user steps</p>'
            + '<details><summary>Safety and compatibility</summary><dl>' + safety
            + f'<dt>iOS versions</dt><dd>{display(", ".join(preset["ios_versions"]))}</dd>'
            + '<dt>Driver requirements</dt><dd>' + pre(preset["driver_requirements"]) + '</dd></dl></details>'
            + '<details><summary>Parameters</summary>' + ("<dl>" + parameters + "</dl>" if parameters else "<p>No parameters.</p>")
            + '</details><details><summary>Ordered steps</summary><ol>' + steps + "</ol></details></article>")


def csp_hash(value):
    return "'sha256-" + base64.b64encode(hashlib.sha256(value.encode("utf-8")).digest()).decode("ascii") + "'"


def safe_script_data(value):
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
            .replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e"))


def render_preview(manifests):
    if not 1 <= len(manifests) <= MAX_PREVIEW_PRESETS:
        raise StudioError(f"Interactive preview accepts 1 to {MAX_PREVIEW_PRESETS} presets")
    presets = sorted((require_manifest(preset) for preset in manifests),
                     key=lambda p: (p["id"], p["version"], digest(canonical_json(p))))
    categories = "".join(f'<option value="{display(category)}">{display(category)}</option>'
                         for category in sorted({preset["category"] for preset in presets}))
    options = "".join(f'<option value="{index}">{display(preset["title"])} · {display(preset["version"])} · {display(preset["id"])}</option>'
                      for index, preset in enumerate(presets))
    cards = "".join(render_card(preset) for preset in presets)
    data = {"comparisons": {}}
    size = len(cards.encode("utf-8"))
    if size > MAX_PREVIEW_BYTES:
        raise StudioError("Preset preview is too large")
    for i, first in enumerate(presets):
        for j, second in enumerate(presets):
            if i != j:
                report = confirmed_compare(first, second)
                size += len(safe_script_data(report).encode("utf-8"))
                if size > MAX_PREVIEW_BYTES:
                    raise StudioError("Comparison preview is too large; select fewer presets")
                data["comparisons"][f"{i}:{j}"] = report
    csp = ("default-src 'none'; style-src " + csp_hash(STYLE) + "; script-src " + csp_hash(SCRIPT)
           + "; connect-src 'none'; img-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{escape(csp, quote=True)}">
<title>Preset Studio · Offline review</title><style>{STYLE}</style></head>
<body><main><header><span class="eyebrow">iOS Setup Skills · local workspace</span>
<h1>Preset Studio</h1><p>Inspect validated preset plans, compare their implications and decide what needs a separate human review.</p>
<p class="notice"><strong>Review only.</strong> Nothing on this page operates a device, applies a preset, grants confirmation or contacts a network.</p></header>
<section class="panel" aria-labelledby="browse-title"><h2 id="browse-title">Browse presets</h2>
<div id="filters" hidden><div class="controls"><label>Search <input id="search" type="search"></label>
<label>Category <select id="category"><option value="">All categories</option>{categories}</select></label>
<label><span>Confirmation gates only</span><input type="checkbox" id="gates"></label>
<button type="button" id="reset">Reset filters</button></div><p role="status" id="filter-status"></p></div></section>
<div class="grid">{cards}</div>
<section class="panel" aria-labelledby="compare-title"><h2 id="compare-title">Compare two presets</h2>
<p>Safety-affecting changes and confirmation gates are decision reminders, not approvals to execute.</p>
<noscript><p>Enable JavaScript locally to compare plans. All preset details remain available above.</p></noscript>
<div id="compare-controls" class="controls" hidden><label>Before <select id="before"><option value="">Choose preset</option>{options}</select></label>
<label>After <select id="after"><option value="">Choose preset</option>{options}</select></label></div>
<div id="comparison" aria-live="polite"></div></section></main>
<script type="application/json" id="studio-data">{safe_script_data(data)}</script><script>{SCRIPT}</script></body></html>
"""
    encoded = html.encode("utf-8")
    if len(encoded) > MAX_PREVIEW_BYTES:
        raise StudioError("Preview exceeds the output byte limit")
    return encoded
