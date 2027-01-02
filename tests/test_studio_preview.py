import base64
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from studio_manifest import StudioError, load_manifest, load_many
from studio_preview import SCRIPT, STYLE, render_preview


class PreviewParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.scripts = []
        self.styles = []
        self.csp = None
        self.active = None

    def handle_starttag(self, tag, attrs):
        pairs = dict(attrs)
        self.tags.append((tag, pairs))
        if tag == "meta" and pairs.get("http-equiv") == "Content-Security-Policy":
            self.csp = pairs.get("content")
        if tag == "script":
            self.scripts.append((pairs, ""))
            self.active = "script"
        if tag == "style":
            self.styles.append("")
            self.active = "style"

    def handle_data(self, data):
        if self.active == "script":
            attrs, old = self.scripts[-1]
            self.scripts[-1] = (attrs, old + data)
        elif self.active == "style":
            self.styles[-1] += data

    def handle_endtag(self, tag):
        if tag == self.active:
            self.active = None


class StudioPreviewTests(unittest.TestCase):
    def test_preview_is_deterministic_and_embeds_all_pairwise_review_data(self):
        presets = [data for data, _ in load_many([])]
        html = render_preview(presets)
        self.assertEqual(html, render_preview(list(reversed(presets))))
        parser = PreviewParser()
        parser.feed(html.decode("utf-8"))
        self.assertEqual(sum(tag == "article" for tag, _ in parser.tags), 3)
        self.assertEqual(len(parser.scripts), 2)
        self.assertEqual(parser.scripts[0][0]["type"], "application/json")
        data = json.loads(parser.scripts[0][1])
        self.assertEqual(len(data["comparisons"]), 6)
        for key, report in data["comparisons"].items():
            first, second = key.split(":")
            self.assertNotEqual(first, second)
            self.assertEqual(report["execution"], "review_only_no_changes_applied")
            self.assertIn("after_confirmations", report)
            self.assertEqual(report["summary"]["total"], len(report["changes"]))

    def test_preview_csp_exact_hashes_no_network_external_assets_or_unsafe_dom(self):
        manifest, _ = load_manifest("calm-notifications")
        parser = PreviewParser()
        parser.feed(render_preview([manifest]).decode("utf-8"))
        self.assertEqual(parser.scripts[-1][1], SCRIPT)
        self.assertEqual(parser.styles[0], STYLE)
        for source in (SCRIPT, STYLE):
            expected = base64.b64encode(hashlib.sha256(source.encode("utf-8")).digest()).decode("ascii")
            self.assertIn("'sha256-" + expected + "'", parser.csp)
        self.assertIn("default-src 'none'", parser.csp)
        self.assertIn("connect-src 'none'", parser.csp)
        self.assertNotIn("unsafe-inline", parser.csp)
        for tag, attrs in parser.tags:
            self.assertNotIn("src", attrs)
            self.assertNotIn("href", attrs)
            self.assertFalse(any(key.startswith("on") for key in attrs))
        for expression in ("innerHTML", "fetch(", "XMLHttpRequest", "eval(", "localStorage", "document.cookie"):
            self.assertNotIn(expression, SCRIPT)
        self.assertIn("textContent", SCRIPT)
        self.assertIn("aria-live", render_preview([manifest]).decode("utf-8"))

    def test_manifest_markup_and_script_end_tag_stay_data(self):
        manifest, _ = load_manifest("calm-notifications")
        changed = copy.deepcopy(manifest)
        changed["title"] = '<img src=x onerror=alert(1)>'
        changed["summary"] = 'Synthetic </script><script>alert(1)</script> review text.'
        changed["steps"][0]["notes"] = '<iframe src="https://invalid.example"></iframe>'
        data = render_preview([manifest, changed])
        parser = PreviewParser()
        parser.feed(data.decode("utf-8"))
        self.assertEqual(len(parser.scripts), 2)
        self.assertFalse(any(tag in ("img", "iframe") for tag, _ in parser.tags))
        self.assertIn(b"&lt;img", data)
        self.assertIn(b"\\u003c/script\\u003e", data)
        embedded = json.loads(parser.scripts[0][1])
        self.assertTrue(any("</script>" in json.dumps(diff) for diff in embedded["comparisons"].values()))

    def test_preview_refuses_unsafe_manifest_empty_and_large_selection(self):
        manifest, _ = load_manifest("calm-notifications")
        changed = copy.deepcopy(manifest)
        changed["safety"]["allow_app_deletion"] = True
        for items in ([], [manifest] * 13, [changed]):
            with self.assertRaises(StudioError):
                render_preview(items)

    def test_preview_cli_output_and_no_source_mutation(self):
        source = ROOT / "presets" / "calm-notifications" / "setup.json"
        before = source.read_bytes()
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "preview.html"
            result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "preset_studio.py"),
                                     "preview", str(source), "--output", str(output)], capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
            self.assertTrue(output.is_file())
            self.assertEqual(source.read_bytes(), before)
            self.assertIn(b"Review only", output.read_bytes())
