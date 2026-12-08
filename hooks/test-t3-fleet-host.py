#!/usr/bin/env python3
"""Offline tests for hooks/t3-fleet-host.py: thread-starting T3 calls must name a host."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

HOOK = Path(__file__).with_name("t3-fleet-host.py")
HOST = "631fc299-64c4-4320-9de6-6227a1e257ee"


def run(event: object) -> subprocess.CompletedProcess:
    text = event if isinstance(event, str) else json.dumps(event)
    return subprocess.run(["python3", str(HOOK)], input=text, capture_output=True, text=True)


def call(tool: str, tool_input: dict) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": f"mcp__t3-code__{tool}", "tool_input": tool_input}


def deferred_call(inner_name: str, arguments: object) -> dict:
    return call("tool_call", {"name": inner_name, "arguments": arguments})


class T3FleetHostHookTest(unittest.TestCase):
    def assert_blocked(self, done: subprocess.CompletedProcess) -> None:
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("t3_environment_read", done.stderr)
        self.assertIn("environmentId", done.stderr)
        self.assertIn("Io/docker-box", done.stderr)

    def assert_allowed(self, done: subprocess.CompletedProcess) -> None:
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr, "")

    def test_delegate_task_needs_target_environment(self) -> None:
        self.assert_blocked(run(call("delegate_task", {"task": "x"})))
        self.assert_blocked(run(call("delegate_task", {"task": "x", "target": {"model": "m"}})))
        self.assert_blocked(run(call("delegate_task", {"task": "x", "target": {"environmentId": " "}})))
        self.assert_allowed(run(call("delegate_task", {"task": "x", "target": {"environmentId": HOST}})))

    def test_thread_launch_needs_environment(self) -> None:
        self.assert_blocked(run(call("t3_thread_launch", {"title": "x"})))
        self.assert_allowed(run(call("t3_thread_launch", {"title": "x", "environmentId": HOST})))

    def test_deferred_tool_call_enforces_host_placement(self) -> None:
        self.assert_blocked(run(deferred_call("delegate_task", {"task": "x"})))
        self.assert_blocked(run(deferred_call("  delegate_task  ", {"task": "x"})))
        self.assert_blocked(run(deferred_call("delegate_task", {"task": "x", "target": {"model": "m"}})))
        self.assert_blocked(run(deferred_call("delegate_task", None)))
        self.assert_allowed(run(deferred_call("delegate_task", {"task": "x", "target": {"environmentId": HOST}})))
        self.assert_allowed(run(deferred_call("delegate_task", json.dumps({"task": "x", "target": {"environmentId": HOST}}))))
        self.assert_blocked(run(deferred_call("delegate_task", json.dumps({"task": "x"}))))
        self.assert_blocked(run(deferred_call("delegate_task", "{not-json")))
        self.assert_blocked(run(deferred_call("t3_thread_launch", {"title": "x"})))
        self.assert_allowed(run(deferred_call("t3_thread_launch", {"title": "x", "environmentId": HOST})))
        self.assert_allowed(run(deferred_call("t3_thread_launch", json.dumps({"title": "x", "environmentId": HOST}))))
        self.assert_allowed(run(deferred_call("t3_thread_read", {"threadId": "x"})))
        self.assert_allowed(run(deferred_call("create_threads", {"threads": [{"prompt": "x"}]})))
        # Non-string deferred tool names must not crash with TypeError
        self.assert_allowed(run(call("tool_call", {"name": ["delegate_task"], "arguments": {}})))
        self.assert_allowed(run(call("tool_call", {"name": {"a": 1}, "arguments": {}})))

    def test_other_tools_and_bad_input_pass(self) -> None:
        # create_threads always runs on the caller's host, so naming a host would change nothing.
        self.assert_allowed(run(call("create_threads", {"threads": [{"prompt": "x"}]})))
        self.assert_allowed(run(call("t3_thread_read", {"threadId": "x"})))
        self.assert_allowed(run({"tool_name": "Bash", "tool_input": {"command": "ls"}}))
        self.assert_allowed(run("not json"))


if __name__ == "__main__":
    unittest.main()
