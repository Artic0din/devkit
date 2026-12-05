#!/usr/bin/env python3
"""Claude Code / Codex PreToolUse hook: every T3 call that starts a thread names its host.

T3 runs a `delegate_task`, `t3_thread_launch` or `create_threads` thread on the caller's
own Mac when the call carries no `environmentId`, so a busy home host gets every new
thread. Blocking those calls (exit 2, reason on stderr) makes the agent read fleet load
and pick a host. Passing the home host's own ID is allowed.
"""

from __future__ import annotations

import json
import re
import sys

TOOL = re.compile(r"^mcp__t3[-_]code__(delegate_task|t3_thread_launch|create_threads)$")
REASON = (
    "Name a host for this thread. Read `t3_environment_read` for Max, Rex and Ace "
    "(hosts from `t3_environment_links`), then pass the least-loaded host that has the project "
    "as `environmentId` (`target.environmentId` for delegate_task and each create_threads entry). "
    "Pass your own host's ID when the work needs this Mac's uncommitted state, simulators or "
    "browser sign-ins. See docs/agent-operations.md#t3-code-fleet."
)


def has_host(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


def placed(tool: str, args: dict) -> bool:
    if tool == "t3_thread_launch":
        return has_host(args.get("environmentId"))
    if tool == "delegate_task":
        target = args.get("target")
        return isinstance(target, dict) and has_host(target.get("environmentId"))
    threads = args.get("threads")
    return (
        isinstance(threads, list)
        and len(threads) > 0
        and all(isinstance(t, dict) and isinstance(t.get("target"), dict) and has_host(t["target"].get("environmentId")) for t in threads)
    )


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0  # placement guard, not a security boundary: unreadable input must not stop work
    if not isinstance(event, dict):
        return 0
    match = TOOL.match(str(event.get("tool_name", "")))
    args = event.get("tool_input")
    if not match or not isinstance(args, dict) or placed(match.group(1), args):
        return 0
    print(REASON, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
