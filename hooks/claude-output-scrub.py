#!/usr/bin/env python3
"""Claude Code PostToolUse hook: redact secret-shaped Bash output using hooks/codex/output_scrub.py."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys


def _load_scrub_module():
    target = Path(__file__).resolve().parent / "codex" / "output_scrub.py"
    spec = importlib.util.spec_from_file_location("devkit_output_scrub", target)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load output_scrub module from {target}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _redact_value(value: object, scrub) -> tuple[object, bool]:
    if isinstance(value, str):
        return scrub.redact(value)
    if isinstance(value, dict):
        redacted = {}
        changed = False
        for k, v in value.items():
            clean_v, item_changed = _redact_value(v, scrub)
            redacted[k] = clean_v
            changed = changed or item_changed
        return redacted, changed
    if isinstance(value, list):
        redacted_list = []
        changed = False
        for item in value:
            clean_item, item_changed = _redact_value(item, scrub)
            redacted_list.append(clean_item)
            changed = changed or item_changed
        return redacted_list, changed
    return value, False


def _redact_response(response: object, scrub) -> tuple[object, bool, str, str]:
    """Return (updated_tool_output, changed, clean_stdout, clean_stderr) preserving response shape."""
    if isinstance(response, str):
        clean, changed = scrub.redact(response)
        return clean, changed, clean, ""
    if isinstance(response, dict):
        if "stdout" in response or "stderr" in response:
            stdout = response.get("stdout", "")
            stderr = response.get("stderr", "")
            if not isinstance(stdout, str) or not isinstance(stderr, str):
                raise ValueError("Bash stdout/stderr fields must be strings")
            updated, changed = _redact_value(response, scrub)
            assert isinstance(updated, dict)
            clean_stdout = updated.get("stdout", "") if "stdout" in updated else ""
            clean_stderr = updated.get("stderr", "") if "stderr" in updated else ""
            return updated, changed, clean_stdout, clean_stderr
        if "output" in response and isinstance(response["output"], str):
            updated, changed = _redact_value(response, scrub)
            assert isinstance(updated, dict)
            return updated, changed, updated["output"], ""
        if "content" in response and isinstance(response["content"], str):
            updated, changed = _redact_value(response, scrub)
            assert isinstance(updated, dict)
            return updated, changed, updated["content"], ""
    raise ValueError("Unsupported Claude Code Bash tool_response shape")


def _emit_replacement(updated_output: object, reason: str, event_name: str = "PostToolUse") -> None:
    if event_name == "PostToolUseFailure":
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PostToolUseFailure",
                        "additionalContext": reason,
                    }
                }
            )
        )
        return
    print(
        json.dumps(
            {
                "decision": "block",
                "reason": reason,
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "updatedToolOutput": updated_output,
                },
            }
        )
    )


def main() -> int:
    event_name = "PostToolUse"
    try:
        scrub = _load_scrub_module()
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("Hook payload must be a JSON object")
        raw_event = payload.get("hook_event_name")
        if raw_event in ("PostToolUse", "PostToolUseFailure"):
            event_name = raw_event
        tool_name = payload.get("tool_name")
        if not isinstance(tool_name, str) or not tool_name:
            raise ValueError("Hook payload tool_name must be a non-empty string")
        if tool_name != "Bash":
            return 0
        if event_name == "PostToolUseFailure":
            raw_err = payload.get("error")
            if not isinstance(raw_err, str):
                return 0
            clean_err, changed = scrub.redact(raw_err)
            if changed:
                limit = int(getattr(scrub, "PREVIEW_CHARACTERS", 6000))
                reason = (
                    "Failed Bash output contained secret-shaped text; treat raw error output as sensitive "
                    "and use only the redacted preview below:\n" + clean_err[:limit]
                )
                _emit_replacement(clean_err, reason, event_name="PostToolUseFailure")
            return 0
        if "tool_response" not in payload:
            return 0
        updated, changed, clean_stdout, clean_stderr = _redact_response(payload["tool_response"], scrub)
        if changed:
            limit = int(getattr(scrub, "PREVIEW_CHARACTERS", 6000))
            reason = (
                "Original tool output was replaced because it contained secret-shaped text. "
                "The command already ran; do not repeat it merely because its output was redacted. "
                f"Redacted stdout (first {limit} characters):\n"
                + clean_stdout[:limit]
                + f"\nRedacted stderr (first {limit} characters):\n"
                + clean_stderr[:limit]
            )
            _emit_replacement(updated, reason, event_name="PostToolUse")
        return 0
    except (AttributeError, KeyError, RuntimeError, TypeError, ValueError, OSError, RecursionError):
        # Emit a Bash-shaped replacement so Claude Code hides the unparseable original tool output.
        _emit_replacement(
            {"stdout": "[REDACTED_OUTPUT]", "stderr": "", "interrupted": False},
            "Tool output withheld: output filter could not process the result.",
            event_name=event_name,
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
