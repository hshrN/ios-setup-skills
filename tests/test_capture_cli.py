import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "capture_cli.py"
FIXTURES = ROOT / "tests" / "fixtures" / "capture"
MINIMAL = ROOT / "presets" / "minimal-home" / "setup.json"
CALM = ROOT / "presets" / "calm-notifications" / "setup.json"

def run(*args):
    return subprocess.run([sys.executable, "-B", str(CLI), *map(str, args)], cwd=ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, check=False)

class PreviewParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.csp = []
        self.style = ""
        self.in_style = False
        self.assets = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("http-equiv", "").lower() == "content-security-policy":
            self.csp.append(attrs.get("content", ""))
        if tag == "style":
            self.in_style = True
        for key, value in attrs.items():
            if key in ("src", "href", "action", "srcset") or key.startswith("on"):
                self.assets.append((key, value))

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False

    def handle_data(self, data):
        if self.in_style:
            self.style += data

class CaptureCLITests(unittest.TestCase):
    def test_required_audit_plan_and_diff_entrypoints_byte_identical(self):
        commands = [
            ("audit", "--preset", MINIMAL, "--format", "json"),
            ("plan", "--preset", MINIMAL, "--format", "json"),
            ("diff", "--before", MINIMAL, "--after", CALM, "--format", "json"),
            ("diff", "--before", MINIMAL, "--after", CALM, "--format", "markdown"),
        ]
        for command in commands:
            with self.subTest(command=command[0]):
                first, second = run(*command), run(*command)
                self.assertEqual(first.returncode, 0, first.stderr)
                self.assertEqual(second.returncode, 0)
                self.assertEqual(first.stdout, second.stdout)
        audit = json.loads(run(*commands[0]).stdout)
        plan = json.loads(run(*commands[1]).stdout)
        self.assertEqual(audit["status"], "pass")
        self.assertEqual(plan["summary"]["steps"], 8)
        self.assertEqual(plan["summary"]["executed"], 0)

    def test_ingest_validates_actual_output_and_refuses_overwrite(self):
        data = FIXTURES / "omissions.json"
        prior = data.read_bytes()
        with tempfile.TemporaryDirectory() as root:
            outputs = []
            for label in ("first", "second"):
                folder = Path(root) / label / "captured-setup"
                folder.mkdir(parents=True)
                output = folder / "setup.json"
                completed = run("ingest", "--capture", data, "--out", output)
                self.assertEqual(completed.returncode, 0, completed.stdout)
                self.assertEqual(json.loads(completed.stdout)["status"], "warn")
                self.assertNotIn(b"SYNTHETIC-DISCARD", output.read_bytes() + completed.stdout)
                validation = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "validate_setup.py"), str(output)],
                                            cwd=ROOT, capture_output=True, check=False)
                self.assertEqual(validation.returncode, 0, validation.stderr)
                outputs.append(output.read_bytes())
                denied = run("ingest", "--capture", data, "--out", output)
                self.assertEqual(denied.returncode, 2)
                self.assertEqual(output.read_bytes(), outputs[-1])
            self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(data.read_bytes(), prior)

    def test_blocked_and_malformed_inputs_emit_no_output_file_or_raw_values(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            output = root / "captured-setup" / "setup.json"
            output.parent.mkdir()
            samples = [b'{"capture_version":1,"capture_version":2}',
                       b'{"SYNTHETIC-PRIVATE-PARSE":NaN}', b'{"SYNTHETIC-PRIVATE-PARSE":',
                       b'{}']
            for index, sample in enumerate(samples):
                source = root / (str(index) + ".json")
                source.write_bytes(sample)
                result = run("ingest", "--capture", source, "--out", output)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(output.exists())
                self.assertNotIn(b"SYNTHETIC-PRIVATE-PARSE", result.stdout + result.stderr)
                self.assertEqual(json.loads(result.stdout)["status"], "block")
            result = run("ingest", "--capture", FIXTURES / "protected.json", "--out", output)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(output.exists())
            self.assertNotIn(b"Face ID & Passcode", result.stdout + result.stderr)

    def test_html_preview_has_strict_csp_hashed_css_and_no_remote_or_unprojected_content(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            draft = json.loads(MINIMAL.read_text())
            draft["title"] = "<script>SYNTHETIC-RAW</script>"
            draft["steps"][1]["notes"] = "<img src=x onerror=SYNTHETIC-RAW>"
            source = root / "manifest.json"
            source.write_text(json.dumps(draft), encoding="utf-8")
            outputs = []
            for label in ("one", "two"):
                page = root / (label + ".html")
                result = run("preview", "--preset", source, "--html-out", page)
                self.assertEqual(result.returncode, 0, result.stdout)
                raw = page.read_bytes()
                outputs.append(raw)
                self.assertNotIn(b"SYNTHETIC-RAW", raw)
                for text in (b"http://", b"https://", b"<script", b"<img", b"<iframe", b"<form"):
                    self.assertNotIn(text, raw.lower())
                parser = PreviewParser()
                parser.feed(raw.decode())
                self.assertEqual(len(parser.csp), 1)
                self.assertEqual(parser.assets, [])
                expected_hash = base64.b64encode(hashlib.sha256(parser.style.encode()).digest()).decode()
                self.assertIn("style-src 'sha256-" + expected_hash + "'", parser.csp[0])
                for directive in ("default-src 'none'", "script-src 'none'", "connect-src 'none'", "form-action 'none'", "base-uri 'none'"):
                    self.assertIn(directive, parser.csp[0])
                self.assertIn("table", parser.tags)
                self.assertIn(b"Not executed", raw)
                self.assertIn(b"record_actual_prior_value_stop_if_unknown_or_already_matching", raw)
                self.assertIn(b"fresh_redacted_postcondition_check", raw)
            self.assertEqual(outputs[0], outputs[1])

    def test_symlink_and_input_alias_outputs_refused(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            copied = root / "manifest.json"
            copied.write_bytes(MINIMAL.read_bytes())
            alias = root / "preview.html"
            alias.symlink_to(copied)
            prior = copied.read_bytes()
            result = run("preview", "--preset", copied, "--html-out", alias)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(copied.read_bytes(), prior)
            result = run("preview", "--preset", copied, "--html-out", copied)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(copied.read_bytes(), prior)

    def test_argument_error_does_not_echo_unrecognized_data(self):
        result = run("SYNTHETIC-PRIVATE-ARGUMENT")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(b"SYNTHETIC-PRIVATE-ARGUMENT", result.stdout + result.stderr)

if __name__ == "__main__":
    unittest.main()
