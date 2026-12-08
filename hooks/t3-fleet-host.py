#!/usr/bin/env python3
"""Claude Code PreToolUse hook: every T3 call that can start a thread elsewhere names its host.

T3 runs a `delegate_task` or `t3_thread_launch` thread on the caller's own host when the
call carries no `environmentId`, so a busy home host gets every new thread. Blocking
those calls (exit 2, reason on stderr) makes the agent read fleet load and pick a host.
Intercepts both direct (`mcp__t3-code__delegate_task`, `mcp__t3-code__t3_thread_launch`)
and deferred (`mcp__t3-code__tool_call` with `name` in that set) invocations.
Passing the home host's own ID is allowed. `create_threads` is not checked: T3 always
runs it on the caller's host and ignores `target.environmentId`.
"""

from __future__ import annotations

import json
import re
import sys

DIRECT_TOOL = re.compile(r"^mcp__t3-code__(delegate_task|t3_thread_launch)$")
DEFERRED_TOOL = "mcp__t3-code__tool_call"
TARGET_TOOLS = {"delegate_task", "t3_thread_launch"}

REASON = (
    "Name a host for this thread. Read `t3_environment_read` across the reachable fleet "
    "(Metis/Max, Europa/Rex, Callisto/Ace, Io/docker-box from `t3_environment_links`), then pass "
    "the least-loaded host that has the project as `target.environmentId` for delegate_task, or "
    "as `environmentId` plus that host's `projectId` (from `t3_project_list`) for t3_thread_launch. "
    "Pass your own host's ID when the work needs this host's uncommitted state, simulators or "
    "browser sign-ins. See docs/agent-operations.md#t3-code-fleet."
)


def has_host(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


def placed(tool: str, args: dict) -> bool:
    if tool == "t3_thread_launch":
        return has_host(args.get("environmentId"))
    target = args.get("target")
    return isinstance(target, dict) and has_host(target.get("environmentId"))


def resolve_call(tool_name: str, tool_input: object) -> tuple[str, dict] | None:
    if not isinstance(tool_input, dict):
        return None
    match = DIRECT_TOOL.match(tool_name)
    if match:
        return match.group(1), tool_input
    if tool_name == DEFERRED_TOOL:
        inner_name = tool_input.get("name")
        if isinstance(inner_name, str):
            inner_name = inner_name.strip()
            if inner_name in TARGET_TOOLS:
                inner_args = tool_input.get("arguments")
                if isinstance(inner_args, str):
                    try:
                        inner_args = json.loads(inner_args)
                    except ValueError:
                        inner_args = None
                return inner_name, inner_args if isinstance(inner_args, dict) else {}
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0  # placement guard, not a security boundary: unreadable input must not stop work
    if not isinstance(event, dict):
        return 0
    resolved = resolve_call(str(event.get("tool_name", "")), event.get("tool_input"))
    if not resolved:
        return 0
    tool, args = resolved
    if placed(tool, args):
        return 0
    print(REASON, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
