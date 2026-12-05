# Hooks

`hooks/claude-worktree.py`, `hooks/claude-session-env.sh`, `hooks/t3-fleet-host.py` and `hooks/codex/` hold the Claude Code and Codex hook scripts; their tests sit beside them.
`hooks/t3-fleet-host.py` is a PreToolUse hook for both agents that blocks T3 thread-starting calls without an `environmentId`, so new threads spread across the fleet ([T3 Code fleet](../docs/agent-operations.md#t3-code-fleet)).
