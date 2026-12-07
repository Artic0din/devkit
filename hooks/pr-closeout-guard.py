#!/usr/bin/env python3
"""Claude Code Stop hook: block stopping on an unmerged or uncleaned own-repo PR.

Prevents an agent from ending its turn as "done" while sitting on an own-repo
feature branch whose PR is still OPEN (unresolved review threads, pending/failing
CI, BEHIND/DIRTY, or ready to squash-merge) or already MERGED with leftover
branch/worktree cleanup still pending.

Safety boundaries:
- Never loops: exits 0 immediately when `stop_hook_active` is true.
- Never blocks on default branches (`main`/`master`), detached HEAD, non-git
  directories, upstream/third-party repos, or dirty work-in-progress trees with
  no PR yet.
- Never blocks when `gh` is unavailable or rate-limited (graceful exit 0).
- Set `PR_CLOSEOUT_GUARD_SKIP=1` for explicit local-only / do-not-merge tasks.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import sys
from typing import Any, Dict, Optional

DEFAULT_BRANCHES = {"main", "master"}


def load_closeout_check():
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "pr-closeout-check"
    loader = importlib.machinery.SourceFileLoader("pr_closeout_check_mod", str(script_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def evaluate_stop(
    event: Dict[str, Any],
    pr_override: Optional[Dict[str, Any]] = None,
    lookup_ok_override: Optional[bool] = None,
) -> Optional[str]:
    """Return a block reason string, or None to allow stopping."""
    if event.get("stop_hook_active"):
        return None
    if os.environ.get("PR_CLOSEOUT_GUARD_SKIP") == "1":
        return None

    cwd_raw = event.get("cwd") or os.getcwd()
    cwd = Path(str(cwd_raw)).expanduser()
    if not cwd.exists():
        return None

    mod = load_closeout_check()
    repo = mod.git_root(cwd)
    if repo is None:
        return None

    branch = mod.current_branch(repo)
    sweep = mod.load_agent_sweep()
    default_ref = sweep.default_ref(repo)
    default_branches = set(DEFAULT_BRANCHES)
    if default_ref:
        default_branches.add(default_ref.split("/", 1)[-1])
    if not branch or branch in default_branches:
        return None

    repo_slug = mod.infer_repo_slug(repo)
    if not repo_slug or not mod.is_own_repo(repo_slug, mod.parse_own_owners(None)):
        return None

    if pr_override is not None or lookup_ok_override is not None:
        pr = pr_override or None
        lookup_ok = True if lookup_ok_override is None else lookup_ok_override
    else:
        pr, lookup_ok = mod.fetch_pr_state_gh(repo_slug, None, branch)

    if not lookup_ok:
        return None

    if not pr:
        # If the agent committed work on an own-repo feature branch and is clean,
        # block stopping before pushing and opening the PR (Hard Rule 9).
        status_res = mod.run_cmd(["git", "status", "--porcelain"], cwd=repo)
        if status_res.returncode == 0 and not status_res.stdout.strip():
            base_ref = default_ref
            if not base_ref:
                for candidate in ("origin/main", "origin/master", "main", "master"):
                    if mod.run_cmd(["git", "rev-parse", "--verify", "--quiet", candidate], cwd=repo).returncode == 0:
                        base_ref = candidate
                        break
            if base_ref:
                ahead_res = mod.run_cmd(["git", "rev-list", "--count", f"{base_ref}..HEAD"], cwd=repo)
                if ahead_res.returncode == 0 and ahead_res.stdout.strip().isdigit():
                    ahead = int(ahead_res.stdout.strip())
                    if ahead > 0:
                        return (
                            f"Own-repo branch `{branch}` ({repo_slug}) has {ahead} committed change(s) "
                            f"ahead of `{base_ref}` with no PR open. Follow Hard Rule 9: push the branch, "
                            "open the PR without asking, run babysit-pr, resolve comments, squash-merge once "
                            "green, and complete closeout before stopping."
                        )
        return None

    state = str(pr.get("state") or "").upper()
    number = pr.get("number", "?")
    if state == "OPEN":
        blockers, _ = mod.evaluate_pr_gate(pr, own_repo=True, quota_fallback=False)
        if blockers:
            joined = "; ".join(blockers)
            return (
                f"Own-repo PR #{number} ({repo_slug}) is not closed out: {joined}. "
                "Follow Hard Rule 9: run babysit-pr, resolve every comment, squash-merge once green, "
                "and complete cleanup before stopping."
            )
    elif state == "MERGED":
        head_res = mod.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo)
        head_oid = head_res.stdout.strip() if head_res.returncode == 0 else ""
        pr_head_oid = str(pr.get("headRefOid") or "")
        if pr_head_oid and head_oid and head_oid != pr_head_oid:
            return (
                f"Own-repo branch `{branch}` ({repo_slug}) has new local commit(s) beyond merged "
                f"PR #{number} ({pr_head_oid[:8]}). Push and open a new PR or move your commits to a "
                "fresh branch before stopping."
            )
        return (
            f"Own-repo PR #{number} ({repo_slug}) is already MERGED, but this session is still on "
            f"branch `{branch}`. Complete closeout before stopping: switch to main, fast-forward, "
            "delete local/remote branch, remove task worktree/scratch, and run scripts/pr-closeout-check."
        )
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(event, dict):
        return 0

    pr_override = None
    lookup_ok_override = None
    fixture = os.environ.get("PR_CLOSEOUT_GUARD_PR_JSON")
    if fixture == "NONE":
        pr_override = {}
        lookup_ok_override = True
    elif fixture == "GH_ERROR":
        pr_override = {}
        lookup_ok_override = False
    elif fixture:
        try:
            pr_override = json.loads(Path(fixture).read_text())
            lookup_ok_override = True
        except (OSError, ValueError):
            pr_override = None
            lookup_ok_override = False

    reason = evaluate_stop(event, pr_override=pr_override, lookup_ok_override=lookup_ok_override)
    if reason:
        print(reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
