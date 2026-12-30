"""Contract checks for the text-only, read-only capture walkthrough."""

import json
import re
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / "workflows" / "capture-skill.md"
sys.path.insert(0, str(ROOT / "scripts"))
from validate_setup import validate_manifest


class CaptureSkillDocsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = WORKFLOW.read_text(encoding="utf-8")

    def test_redaction_checklist(self):
        items = re.findall(r"^- \[ \] (.+)$", self.doc, re.MULTILINE)
        for topic in (
            "raw screenshots", "repository", "photos", "wallpapers", "messages",
            "previews", "contact", "email", "apple account", "wi-fi", "carrier",
            "phone numbers", "private focus", "app categories", "no personal data",
        ):
            with self.subTest(topic=topic):
                self.assertTrue(any(topic in item.casefold() for item in items))
        self.assertTrue(any(re.search(r"delete.*scratch screenshots", item, re.I)
                            for item in items))

    def test_worked_example_keeps_only_the_setting(self):
        example = re.search(
            r"^### Sanitized worked example\n(.*?)(?=^## |\Z)",
            self.doc, re.MULTILINE | re.DOTALL,
        )
        self.assertIsNotNone(example)
        body = example.group(1)
        self.assertIn("Before (fictional)", body)
        self.assertIn("Redacted abstraction", body)
        blocks = re.findall(r"^```json\n(.*?)^```$", body, re.MULTILINE | re.DOTALL)
        self.assertEqual(len(blocks), 1)
        raw = blocks[0]
        manifest = json.loads(raw)
        self.assertEqual(validate_manifest(manifest), [])
        self.assertIs(manifest["safety"]["privacy_redacted"], True)
        self.assertTrue(all(step["risk"] == "read_only" for step in manifest["steps"]))
        self.assertIn({"kind": "option_selected", "value": "When Unlocked"},
                      [step["expected_state"] for step in manifest["steps"]])
        for source_only in ("[sender]", "[message]"):
            self.assertIn(source_only, body)
            self.assertNotIn(source_only, raw)

    def test_review_gate_and_local_references(self):
        review = self.doc.split("## 5. Validate & share", 1)[1].casefold()
        self.assertRegex(review, r"stop before sharing or opening a pr")
        self.assertIn("explicit confirmation", review)
        self.assertIn("without confirmation, keep the draft local", review)
        links = re.findall(r"\[[^\]]+\]\((\.\./[^)]+)\)", self.doc)
        self.assertIn("../schema/ios-setup.schema.json", links)
        self.assertIn("../CONTRIBUTING.md", links)
        for link in links:
            with self.subTest(link=link):
                self.assertTrue((WORKFLOW.parent / link).is_file())
