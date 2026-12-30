"""Exercise the gallery as an offline CLI, not just its rendering helpers."""

import json
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "build_gallery.py"
BUNDLED = ROOT / "presets"


class GalleryPage(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.cards = []
        self.in_card = False
        self.inline = {"script": [], "style": []}
        self.inline_tag = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
        if tag == "article":
            self.cards.append([])
            self.in_card = True
        if tag in self.inline:
            self.inline_tag = tag

    def handle_endtag(self, tag):
        if tag == "article":
            self.in_card = False
        if tag == self.inline_tag:
            self.inline_tag = None

    def handle_data(self, data):
        if self.in_card:
            self.cards[-1].append(data)
        if self.inline_tag:
            self.inline[self.inline_tag].append(data)


class BuildGalleryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.output = self.root / "gallery" / "index.html"

    def run_cli(self, presets):
        return subprocess.run(
            [sys.executable, str(CLI), "--presets-dir", str(presets), "--output", str(self.output)],
            cwd=self.root, capture_output=True, text=True, check=False,
        )

    def build(self, presets):
        result = self.run_cli(presets)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.output.read_bytes()

    def fixture(self, folder, data):
        dest = self.root / "presets" / folder / "setup.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(data), encoding="utf-8")
        return dest

    def sample(self):
        return json.loads(next(iter(sorted(BUNDLED.glob("*/setup.json")))).read_text(encoding="utf-8"))

    def test_every_bundled_preset_is_present_and_output_is_deterministic(self):
        first = self.build(BUNDLED)
        self.assertEqual(self.build(BUNDLED), first)
        page = GalleryPage(first.decode("utf-8"))
        manifests = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(BUNDLED.glob("*/setup.json"))]
        self.assertGreater(len(manifests), 0)
        self.assertEqual(len(page.cards), len(manifests))
        for data, card in zip(manifests, page.cards):
            text = "\n".join(card)
            for field in ("title", "id", "version", "category", "summary"):
                self.assertIn(data[field], text)
            for value in data["ios_versions"]:
                self.assertIn(value, text)
            for field in data["safety"]:
                self.assertIn(field, card)
            for name, spec in data["parameters"].items():
                self.assertIn(name, text)
                self.assertIn(spec["description"], text)
            positions = [card.index(s["title"]) for s in data["steps"]]
            self.assertEqual(positions, sorted(positions))
            for step in data["steps"]:
                self.assertIn("Rollback: " + step["rollback"], text)
            self.assertEqual(card.count("Requires confirmation"), sum(s["requires_confirmation"] for s in data["steps"]))
            self.assertEqual(card.count("Manual step"), sum(s["action"] == "manual_step" for s in data["steps"]))

    def test_markup_like_manifest_content_remains_literal_text(self):
        data = self.sample()
        data["title"] = 'Example <em data-test="one">& two</em>'
        data["steps"][0]["rollback"] = 'Restore <b>original</b> & keep "draft".'
        self.fixture(data["id"], data)
        page = GalleryPage(self.build(self.root / "presets").decode("utf-8"))
        self.assertIn(data["title"], page.cards[0])
        self.assertIn("Rollback: " + data["steps"][0]["rollback"], page.cards[0])
        self.assertFalse(any(tag in {"em", "b"} for tag, _ in page.tags))

    def test_assets_controls_and_script_are_self_contained(self):
        page = GalleryPage(self.build(BUNDLED).decode("utf-8"))
        self.assertEqual(sum(tag == "script" for tag, _ in page.tags), 1)
        self.assertTrue("".join(page.inline["script"]).strip())
        self.assertTrue("".join(page.inline["style"]).strip())
        for tag, attrs in page.tags:
            self.assertFalse({"src", "href", "srcset"}.intersection(attrs), (tag, attrs))
        self.assertNotRegex("".join(page.inline["style"]).lower(), r"url\s*\(|@import")
        self.assertTrue(any(tag == "select" and attrs.get("id") == "category" for tag, attrs in page.tags))
        self.assertTrue(any(tag == "input" and attrs.get("type") == "search" for tag, attrs in page.tags))

    def test_invalid_preset_rejects_whole_build_without_replacing_output(self):
        data = self.sample()
        self.fixture(data["id"], data)
        invalid = self.fixture("bad-example", {})
        self.output.parent.mkdir()
        self.output.write_bytes(b"previous gallery")
        result = self.run_cli(self.root / "presets")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(invalid), result.stderr)
        self.assertEqual(self.output.read_bytes(), b"previous gallery")


if __name__ == "__main__":
    unittest.main()
