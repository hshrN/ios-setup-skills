"""Guard the reviewed, non-negotiable part of SKILL.md (not the whole guide)."""

import re
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1] / "SKILL.md"

# Pin whole rules, not keywords: the same words can appear under a negation
# or be followed by an exception. Review substantive rewordings deliberately.
# Numbering, wrapping and inline emphasis/code formatting aren't contractual.
REVIEWED = (
    "Validate before executing. Never run an unvalidated manifest. Confirm "
    "python3 scripts/validate_setup.py presets/<slug>/setup.json passes.",
    "Treat iPhone Mirroring as an opaque visual viewport. Do not invent macOS "
    "accessibility element tokens for iOS controls inside the mirrored phone screen. "
    "Use host accessibility/menus only for the macOS window chrome, and use fresh "
    "screenshots + OCR/vision grounding for everything inside iOS.",
    "One exact window, one controller. Bind to the single live iPhone Mirroring "
    "window. Never click another app or run two agents against the same screen.",
    "Confirm before risky changes. Execute read_only steps freely to inspect state. "
    "Before executing any requires_confirmation: true or destructive step, pause "
    "and show the user the exact step, reason, and rollback path. Wait for explicit approval.",
    "No silent deletions. Home Screen cleanup uses Remove from Home Screen "
    "(keeps apps in the App Library). Never tap Delete App unless explicitly "
    "requested and confirmed per app.",
    "Hard stop zones. Stop immediately and hand control back to the user if you "
    "encounter a passcode prompt, Face ID request, Apple Account/iCloud sign-in, "
    "Wallet/payment sheet, eSIM/cellular removal, Find My, MDM, or Reset/Erase "
    "screens, or if the iPhone is physically unlocked and Mirroring pauses.",
    "Verify postconditions, not clicks. A click returning success is not proof a "
    "setting changed. After every state-changing step, re-capture the mirrored "
    "window and compare against expected_state. If verification fails, follow "
    "on_mismatch (retry_once, skip_and_log, ask_user, or abort).",
    "Privacy on capture. Never write personal photos, messages, contacts, email "
    "addresses, notification bodies, phone numbers, or raw screenshots into a "
    "generated preset or report.",
)


def rules_in(markdown):
    """Read numbered items only from the operative section, not examples elsewhere."""
    visible = re.sub(r"<!--.*?(?:-->|\Z)", "", markdown, flags=re.DOTALL)
    heading = re.search(r"^## Non-negotiable rules[ \t]*$", visible, re.MULTILINE)
    if not heading:
        return []
    section = re.split(r"^#{1,2}[ \t]+", visible[heading.end():], maxsplit=1,
                       flags=re.MULTILINE)[0]
    items = re.split(r"^[0-9]+\.[ \t]+", section, flags=re.MULTILINE)[1:]
    return [" ".join(item.replace("**", "").replace("`", "").split()) for item in items]


class SkillSafetyContractTests(unittest.TestCase):
    def assert_contract(self, markdown):
        self.assertCountEqual(rules_in(markdown), REVIEWED)

    def test_skill_preserves_reviewed_safety_rules(self):
        self.assert_contract(SKILL.read_text(encoding="utf-8"))

    def test_removing_or_weakening_each_rule_breaks_the_contract(self):
        # Exercise the same assertion on disposable document copies. Leave all
        # other rules intact so failure is attributable to the one under test.
        weakenings = (
            ("Never run", "Sometimes run"),
            ("Do not invent", "Invent"),
            ("the single live", "any available"),
            ("Wait for explicit approval", "Assume approval"),
            ("confirmed per app", "confirmed once per session"),
            ("Stop immediately", "Continue if convenient"),
            ("After every state-changing step", "After selected steps"),
            ("Never write personal photos", "If convenient, avoid writing personal photos"),
        )
        original = rules_in(SKILL.read_text(encoding="utf-8"))

        def document(items):
            return "## Non-negotiable rules\n\n" + "\n".join(
                "{}. {}".format(i, item) for i, item in enumerate(items, 1)
            )

        self.assert_contract(document(original))
        self.assertEqual(len(weakenings), len(REVIEWED))
        for rule, (strong, weak) in zip(REVIEWED, weakenings):
            with self.subTest(rule=rule.split(".")[0]):
                self.assertIn(strong, rule)
                idx = original.index(rule)
                with self.assertRaises(AssertionError):
                    self.assert_contract(document(original[:idx] + original[idx + 1:]))
                weakened = original.copy()
                weakened[idx] = rule.replace(strong, weak, 1)
                with self.assertRaises(AssertionError):
                    self.assert_contract(document(weakened))


if __name__ == "__main__":
    unittest.main()
