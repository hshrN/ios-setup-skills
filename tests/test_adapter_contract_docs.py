"""Check the two adapter guides against the schema and their safety contracts."""

import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def section(markdown, title):
    """Read just this H2's body; mentions elsewhere do not satisfy the contract."""
    headings = re.split(r"(?m)^##[ \t]+(?:\d+\.\s+)?([^\n]+)\n", markdown)
    sections = dict(zip(headings[1::2], headings[2::2]))
    return sections[title]


def table_rows(body):
    return re.findall(r"(?m)^\|\s*`([^`]+)`\s*\|\s*([^|\n]+?)\s*\|[ \t]*$", body)


def prose(text):
    return " ".join(text.replace("**", "").split())


class AdapterContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cua = (ROOT / "adapters/cua-driver.md").read_text(encoding="utf-8")
        cls.generic = (ROOT / "adapters/generic-computer-use.md").read_text(encoding="utf-8")
        schema = json.loads((ROOT / "schema/ios-setup.schema.json").read_text(encoding="utf-8"))
        driver = schema["properties"]["driver_requirements"]["properties"]
        cls.capabilities = driver["capabilities"]["items"]["enum"]
        cls.step = schema["$defs"]["step"]["properties"]

    def test_cua_targets_one_live_mirroring_window(self):
        preflight = prose(section(self.cua, "Preflight"))
        self.assertRegex(preflight, r"`list_windows`[^.]*single live window[^.]*iPhone Mirroring")
        self.assertIn("iPhone Mirroring (`com.apple.ScreenContinuity`)", preflight)

    def test_cua_separates_host_and_mirrored_surfaces(self):
        rows = table_rows(section(self.cua, "Two surfaces, two methods"))
        self.assertCountEqual([key for key, _ in rows], self.step["target"]["properties"]["surface"]["enum"])
        methods = dict(rows)
        for term in ("Native window targeting", "`window_id`", "`invoke_menu`", "keyboard shortcuts"):
            self.assertIn(term, methods["host_macos"])
        for term in ("Fresh targeted screenshot", "`include_accessibility_tree: false`",
                     "OCR / vision", "window-coordinate pointer input"):
            self.assertIn(term, methods["ios_mirror"])

    def test_cua_checkpoints_tokens_and_cleanup(self):
        rules = prose(section(self.cua, "Checkpoints & cleanup"))
        self.assertRegex(rules, r"fresh screenshot before each `ios_mirror` action[^.]*"
                                r"after each state-changing step[^.]*`expected_state`")
        self.assertIn("Never invent `element_token`", rules)
        self.assertIn("`end_session` if you started one", rules)
        self.assertRegex(rules, r"do not kill a shared `cua-driver` daemon or close the user's "
                                r"iPhone Mirroring app unless asked")

    def test_generic_maps_each_schema_capability_once(self):
        rows = table_rows(section(self.generic, "Required capability mapping"))
        self.assertCountEqual([key for key, _ in rows], self.capabilities)
        # A name alone, or another capability's description, is not a mapping.
        behaviors = {
            "window_targeting": r"restrict actions.*single.*iPhone Mirroring",
            "screenshot": r"capture.*window image",
            "ocr_or_vision": r"visually.*latest capture",
            "pointer_click": r"tap.*grounded coordinate",
            "pointer_long_press": r"press and hold",
            "pointer_scroll": r"scroll.*inside iOS",
            "keyboard_shortcut": r"Command-1.*iPhone Mirroring window",
            "text_input": r"type into.*search",
        }
        for key, behavior in rows:
            with self.subTest(capability=key):
                self.assertRegex(behavior, re.compile(behaviors[key], re.IGNORECASE))

    def test_generic_verifies_then_handles_mismatch(self):
        body = section(self.generic, "Verification contract")
        self.assertIn('never treat "action dispatched" as step success', prose(body))
        steps = re.split(r"(?m)^\s*\d+\.[ \t]+", body)[1:]
        self.assertEqual(len(steps), 3, "expected a capture, an evaluation, and a mismatch decision")
        capture, evaluate, mismatch = map(prose, steps)
        self.assertIn("fresh image of the exact `iPhone Mirroring` window", capture)
        self.assertIn("Evaluate `expected_state`", evaluate)
        self.assertCountEqual(re.findall(r"`([^`]+)`", evaluate),
                              ["expected_state"] + self.step["expected_state"]["properties"]["kind"]["enum"])
        self.assertIn("does not match, execute `on_mismatch`", mismatch)
        self.assertCountEqual(re.findall(r"`([^`]+)`", mismatch),
                              ["on_mismatch"] + self.step["on_mismatch"]["enum"])

    def test_generic_refuses_unsupported_actions(self):
        refusal = prose(section(self.generic, "Refusal boundaries"))
        self.assertIn("lacks a capability required by a preset", refusal)
        self.assertIn("do not simulate", refusal)
        self.assertIn("Mark that step `manual_step` / blocked", refusal)
        self.assertIn("continue only with independent safe steps", refusal)


if __name__ == "__main__":
    unittest.main()
