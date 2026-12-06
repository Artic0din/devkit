#!/usr/bin/env python3
"""Claude Code PreToolUse hook: every T3 call that can start a thread elsewhere names its host.

T3 runs a `delegate_task` or `t3_thread_launch` thread on the caller's own Mac when the
call carries no `environmentId`, so a busy home host gets every new thread. Blocking
those calls (exit 2, reason on stderr) makes the agent read fleet load and pick a host.
Passing the home host's own ID is allowed. `create_threads` is not checked: T3 always
runs it on the caller's Mac and ignores `target.environmentId`.
"""

from __future__ import annotations

import json
import re
import sys

TOOL = re.compile(r"^mcp__t3-code__(delegate_task|t3_thread_launch)$")
REASON = (
    "Name a host for this thread. Read `t3_environment_read` for Max, Rex and Ace "
    "(hosts from `t3_environment_links`), then pass the least-loaded host that has the project "
    "as `target.environmentId` for delegate_task, or as `environmentId` plus that host's `projectId` "
    "(from `t3_project_list`) for t3_thread_launch. "
    "Pass your own host's ID when the work needs this Mac's uncommitted state, simulators or "
    "browser sign-ins. See docs/agent-operations.md#t3-code-fleet."
)


def has_host(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


def placed(tool: str, args: dict) -> bool:
    if tool == "t3_thread_launch":
        return has_host(args.get("environmentId"))
    target = args.get("target")
    return isinstance(target, dict) and has_host(target.get("environmentId"))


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
