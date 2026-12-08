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
            (clean_stdout, out_changed), (clean_stderr, err_changed) = (
                scrub.redact(stdout),
                scrub.redact(stderr),
            )
            updated = dict(response)
            if "stdout" in response:
                updated["stdout"] = clean_stdout
            if "stderr" in response:
                updated["stderr"] = clean_stderr
            return updated, (out_changed or err_changed), clean_stdout, clean_stderr
        if "output" in response and isinstance(response["output"], str):
            clean, changed = scrub.redact(response["output"])
            return {**response, "output": clean}, changed, clean, ""
        if "content" in response and isinstance(response["content"], str):
            clean, changed = scrub.redact(response["content"])
            return {**response, "content": clean}, changed, clean, ""
    raise ValueError("Unsupported Claude Code Bash tool_response shape")


def _emit_replacement(updated_output: object, reason: str) -> None:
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
    try:
        scrub = _load_scrub_module()
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("Hook payload must be a JSON object")
        tool_name = str(payload.get("tool_name", ""))
        if tool_name and tool_name != "Bash":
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
            _emit_replacement(updated, reason)
        return 0
    except (AttributeError, KeyError, RuntimeError, TypeError, ValueError, OSError, RecursionError):
        # Emit a Bash-shaped replacement so Claude Code hides the unparseable original tool output.
        _emit_replacement(
            {"stdout": "[REDACTED_OUTPUT]", "stderr": "", "interrupted": False},
            "Tool output withheld: output filter could not process the result.",
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
