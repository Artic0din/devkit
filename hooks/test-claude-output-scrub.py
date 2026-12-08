#!/usr/bin/env python3
"""Offline tests for hooks/claude-output-scrub.py."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import unittest


HOOK = Path(__file__).with_name("claude-output-scrub.py")


def run_hook(payload: object) -> subprocess.CompletedProcess[str]:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(["python3", str(HOOK)], input=raw, capture_output=True, text=True, check=False)


class ClaudeOutputScrubTest(unittest.TestCase):
    def test_clean_bash_output_passes_silently(self) -> None:
        res = run_hook({
            "hook_event_name": "PostToolUse",
            "tool_name": "Bash",
            "tool_response": {"stdout": "hello world\n", "stderr": ""},
        })
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "")

    def test_secret_in_stdout_replaces_tool_output_with_redacted_streams(self) -> None:
        fake_gh = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        res = run_hook({
            "hook_event_name": "PostToolUse",
            "tool_name": "Bash",
            "tool_response": {"stdout": f"token={fake_gh}\n", "stderr": "", "interrupted": False},
        })
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["decision"], "block")
        self.assertNotIn(fake_gh, out["reason"])
        hso = out["hookSpecificOutput"]
        self.assertEqual(hso["hookEventName"], "PostToolUse")
        self.assertIsInstance(hso["updatedToolOutput"], dict)
        self.assertNotIn(fake_gh, hso["updatedToolOutput"]["stdout"])
        self.assertIn("[REDACTED_", hso["updatedToolOutput"]["stdout"])
        self.assertFalse(hso["updatedToolOutput"]["interrupted"])

    def test_secret_in_string_output_and_content_fallbacks_are_redacted(self) -> None:
        fake_key = "sk-ant-" + "abcdefghijklmnopqrstuvwxyz123456"
        for resp, check_field in (
            (f"export API_KEY={fake_key}", None),
            ({"output": f"export API_KEY={fake_key}"}, "output"),
            ({"content": f"export API_KEY={fake_key}"}, "content"),
        ):
            with self.subTest(resp=type(resp).__name__, field=check_field):
                res = run_hook({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_response": resp})
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                updated = out["hookSpecificOutput"]["updatedToolOutput"]
                if check_field is None:
                    self.assertIsInstance(updated, str)
                    self.assertNotIn(fake_key, updated)
                else:
                    self.assertIsInstance(updated, dict)
                    self.assertNotIn(fake_key, updated[check_field])
                    self.assertIn("[REDACTED_", updated[check_field])

    def test_post_tool_use_failure_redacts_secret_in_error(self) -> None:
        fake_gh = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2"
        res = run_hook({
            "hook_event_name": "PostToolUseFailure",
            "tool_name": "Bash",
            "error": f"curl failed with token={fake_gh}",
        })
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        hso = out["hookSpecificOutput"]
        self.assertEqual(hso["hookEventName"], "PostToolUseFailure")
        self.assertNotIn(fake_gh, hso["additionalContext"])
        self.assertIn("[REDACTED_", hso["additionalContext"])

    def test_non_bash_tool_is_ignored(self) -> None:
        res = run_hook({
            "hook_event_name": "PostToolUse",
            "tool_name": "Read",
            "tool_response": {"stdout": "ignored", "stderr": ""},
        })
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "")

    def test_mixed_stdout_and_extra_fields_are_all_redacted(self) -> None:
        fake_gh = "ghp_" + "M1n2O3p4Q5r6S7t8U9v0W1x2Y3z4A5b6C7d8"
        fake_key = "sk-ant-" + "zyxwvutsrqponmlkjihgfedcba654321"
        res = run_hook({
            "hook_event_name": "PostToolUse",
            "tool_name": "Bash",
            "tool_response": {
                "stdout": "clean stdout\n",
                "stderr": "",
                "output": f"token={fake_gh}",
                "content": [{"text": f"key={fake_key}"}],
            },
        })
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        updated = out["hookSpecificOutput"]["updatedToolOutput"]
        self.assertNotIn(fake_gh, updated["output"])
        self.assertIn("[REDACTED_", updated["output"])
        self.assertNotIn(fake_key, updated["content"][0]["text"])
        self.assertIn("[REDACTED_", updated["content"][0]["text"])

    def test_malformed_payload_replaces_output_with_placeholder(self) -> None:
        for bad in (
            "not-json",
            {"tool_name": "Bash", "tool_response": {"stdout": 123, "stderr": ""}},
            {"tool_name": ["Bash"], "tool_response": {"stdout": "secret", "stderr": ""}},
            {"tool_name": None, "tool_response": {"stdout": "secret", "stderr": ""}},
            {"tool_response": {"stdout": "secret", "stderr": ""}},
        ):
            with self.subTest(bad=bad):
                res = run_hook(bad)
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["decision"], "block")
                self.assertEqual(
                    out["hookSpecificOutput"]["updatedToolOutput"],
                    {"stdout": "[REDACTED_OUTPUT]", "stderr": "", "interrupted": False},
                )


if __name__ == "__main__":
    unittest.main()
