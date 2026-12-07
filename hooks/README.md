# Hooks

`hooks/claude-worktree.py`, `hooks/claude-session-env.sh`, `hooks/t3-fleet-host.py`, `hooks/pr-closeout-guard.py` and `hooks/codex/` hold the Claude Code and Codex hook scripts; their tests sit beside them.
`hooks/t3-fleet-host.py` is a Claude Code PreToolUse hook that blocks T3 `delegate_task` and `t3_thread_launch` calls without an `environmentId`, so new threads spread across the fleet ([T3 Code fleet](../docs/agent-operations.md#t3-code-fleet)).
`hooks/pr-closeout-guard.py` is a Claude Code Stop hook that blocks ending a turn on an own-repo branch whose PR is still open or merged without closeout ([Merging and closeout](../docs/pr-standards.md#merging-and-closeout)).
