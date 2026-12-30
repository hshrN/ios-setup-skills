"""Offline contract for the two commands readers can copy from the quickstart."""

import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VALIDATE = ["python3", "scripts/validate_setup.py", "--all"]
DISCOVER = ["python3", "-m", "unittest", "discover", "-s", "tests", "-v"]


def python_examples(markdown):
    """Read shell examples only in Quickstart, not incidental mentions elsewhere."""
    section = re.search(r"^## Quickstart[ \t]*\n(.*?)(?=^## |\Z)", markdown, re.M | re.S)
    if not section:
        raise AssertionError("README is missing its Quickstart section")
    commands = []
    for block in re.findall(r"^```(?:bash|sh|shell)[ \t]*\n(.*?)^```[ \t]*$", section[1], re.M | re.S):
        for line in block.splitlines():
            args = shlex.split(line, comments=True)
            if args and args[0] == "python3":
                commands.append(args)
    return commands


class QuickstartDocsTests(unittest.TestCase):
    def test_readme_has_runnable_validation_and_discovery_examples(self):
        commands = python_examples((ROOT / "README.md").read_text(encoding="utf-8"))
        for expected in (VALIDATE, DISCOVER):
            with self.subTest(command=expected):
                self.assertIn(expected, commands)
        # Verify the discovery target without recursively launching this suite.
        test_dir = ROOT / DISCOVER[DISCOVER.index("-s") + 1]
        self.assertTrue(test_dir.is_dir())
        self.assertIn(Path(__file__).resolve(), test_dir.glob("test*.py"))

    def run_validator(self, *args):
        # Use this suite's interpreter; never execute arbitrary README shell text.
        return subprocess.run(
            [sys.executable, "-B", VALIDATE[1], *args],
            cwd=ROOT, capture_output=True, text=True, timeout=15,
        )

    def test_validator_exposes_and_runs_all(self):
        help_result = self.run_validator("--help")
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        # An argparse abbreviation of a renamed flag is not the documented option.
        self.assertRegex(help_result.stdout, r"(?m)^\s*--all(?:[ ,\t]|$)")
        result = self.run_validator(*VALIDATE[2:])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip(), "validator did not report any results")

    def test_validator_processes_multiple_positional_paths(self):
        # Existing non-manifests make this independent of the bundled preset list.
        paths = ["README.md", "scripts/validate_setup.py"]
        result = self.run_validator(*paths)
        self.assertEqual(result.returncode, 1, result.stderr)
        for path in paths:
            with self.subTest(path=path):
                self.assertIn("FAIL " + path, result.stderr.splitlines())
