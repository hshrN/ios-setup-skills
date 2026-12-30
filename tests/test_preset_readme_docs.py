"""The user-facing preset guide is a separate contract from manifest validity."""
import re
import unittest
from pathlib import Path


PRESETS = Path(__file__).resolve().parents[1] / "presets"
REQUIRED = ("What it changes", "Default parameters", "Device test status", "Rollback")
HEADING = re.compile(r"^ {0,3}(#{1,2})[ \t]+(.+?)[ \t]*$", re.MULTILINE)
# A schema-validation result is not evidence of an iPhone run. Require a
# test outcome (positive, negative or pending) in the same clause as a device.
DEVICE = r"\b(?:physical (?:device|phone)|real device|on-device|iphone(?: mirroring)?)\b"
OUTCOME = r"\b(?:untested|(?:not\s+(?:yet\s+)?)?(?:tested|benchmarked)|passed|failed|pending)\b"
# Bound this to a single instruction, not e.g. "Rollback information pending".
UNDO = re.compile(
    r"^\s*(?:[-*]|\d+\.)?\s*(?:restore|re-enable|re-add|reset|disable|"
    r"turn|toggle|adjust|switch|return|select|set|change|remove|undo)\b\s+\S+",
    re.IGNORECASE | re.MULTILINE,
)


def sections(markdown):
    """Find H2 bodies, stopping at the next real H1/H2, not EOF blindly."""
    markdown = re.sub(r"<!--.*?(?:-->|\Z)", "", markdown, flags=re.DOTALL)
    headings = list(HEADING.finditer(markdown))
    result = {}
    for i, heading in enumerate(headings):
        if heading[1] == "##":
            end = headings[i + 1].start() if i + 1 < len(headings) else len(markdown)
            result[heading[2]] = markdown[heading.end():end].strip()
    return result


def readme_problems(markdown):
    bodies = sections(markdown)
    issues = [title for title in REQUIRED if not re.search(r"\w", bodies.get(title, ""))]
    status = bodies.get("Device test status", "")
    if status and not any(
        re.search(DEVICE, clause, re.I) and re.search(OUTCOME, clause, re.I)
        for clause in re.split(r"(?<=[.!?;])\s+|,\s+", status)
    ):
        issues.append("device outcome")
    if bodies.get("Rollback") and not UNDO.search(bodies["Rollback"]):
        issues.append("rollback instruction")
    return issues


class PresetReadmeDocsTests(unittest.TestCase):
    def readmes(self):
        # Discover the guides adjacent to manifests; do not project manifest fields.
        paths = [p.with_name("README.md") for p in sorted(PRESETS.glob("*/setup.json"))]
        self.assertTrue(paths, "No bundled preset guides found")
        return paths

    def test_bundled_guides(self):
        for path in self.readmes():
            with self.subTest(preset=path.parent.name):
                self.assertTrue(path.is_file(), "Missing {}".format(path))
                self.assertEqual(readme_problems(path.read_text(encoding="utf-8")), [])

    def test_missing_empty_and_uninformative_sections(self):
        for path in self.readmes():
            source = path.read_text(encoding="utf-8")
            for title in REQUIRED:
                # Replace the entire section, leaving its neighbors intact.
                pattern = r"(?ms)^## " + re.escape(title) + r"[ \t]*\n.*?(?=^#{1,2}[ \t]+|\Z)"
                for variant, replacement in (("missing", ""), ("empty", "## " + title + "\n\n")):
                    with self.subTest(preset=path.parent.name, title=title, variant=variant):
                        mutated, count = re.subn(pattern, replacement, source)
                        self.assertEqual(count, 1)
                        self.assertIn(title, readme_problems(mutated))
            for title, filler, issue in (
                ("Device test status", "Schema validation passed. Device details to follow.", "device outcome"),
                ("Rollback", "See the device test status above.", "rollback instruction"),
            ):
                with self.subTest(preset=path.parent.name, title=title, variant="uninformative"):
                    original_body = sections(source)[title]
                    self.assertTrue(original_body)
                    mutated = source.replace(original_body, filler, 1)
                    self.assertIn(issue, readme_problems(mutated))


if __name__ == "__main__":
    unittest.main()
