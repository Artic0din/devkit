#!/usr/bin/env python3
"""Offline synthetic tests for hooks/pr-closeout-guard.py."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HOOK = Path(__file__).resolve().with_name("pr-closeout-guard.py")


def run_hook(event: dict, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(event),
        text=True,
        capture_output=True,
        env=merged,
    )


def git(cwd: Path, *args: str) -> None:
    res = subprocess.run(["git", *args], cwd=str(cwd), text=True, capture_output=True)
    assert res.returncode == 0, f"git {' '.join(args)} failed: {res.stderr}"


def make_repo(root: Path, remote_url: str, branch: str = "feat/test") -> Path:
    repo = root / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test User")
    (repo / "a.txt").write_text("hi\n")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-m", "init")
    git(repo, "remote", "add", "origin", remote_url)
    if branch != "main":
        git(repo, "checkout", "-b", branch)
    return repo


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td).resolve()

        # 1. Own-repo open PR with unresolved thread -> blocks (exit 2)
        own_repo = make_repo(tmp / "own", "https://github.com/Artic0din/demo.git", "feat/work")
        open_pr = tmp / "open.json"
        open_pr.write_text(json.dumps({
            "number": 42,
            "state": "OPEN",
            "headRefName": "feat/work",
            "mergeStateStatus": "CLEAN",
            "reviewThreads": {"nodes": [{"isResolved": False, "isOutdated": False}]},
            "commits": {"nodes": []},
        }))
        res = run_hook({"cwd": str(own_repo), "stop_hook_active": False}, {"PR_CLOSEOUT_GUARD_PR_JSON": str(open_pr)})
        assert res.returncode == 2, res.stderr
        assert "PR #42" in res.stderr and "unresolved review thread" in res.stderr, res.stderr

        # 2. stop_hook_active=True -> NEVER loops (exit 0)
        res_loop = run_hook({"cwd": str(own_repo), "stop_hook_active": True}, {"PR_CLOSEOUT_GUARD_PR_JSON": str(open_pr)})
        assert res_loop.returncode == 0, res_loop.stderr

        # 3. Own-repo MERGED PR while still sitting on feature branch -> blocks (exit 2)
        merged_pr = tmp / "merged.json"
        merged_pr.write_text(json.dumps({
            "number": 42,
            "state": "MERGED",
            "headRefName": "feat/work",
            "mergeStateStatus": "UNKNOWN",
            "reviewThreads": {"nodes": []},
            "commits": {"nodes": []},
        }))
        res_merged = run_hook({"cwd": str(own_repo), "stop_hook_active": False}, {"PR_CLOSEOUT_GUARD_PR_JSON": str(merged_pr)})
        assert res_merged.returncode == 2, res_merged.stderr
        assert "already MERGED" in res_merged.stderr, res_merged.stderr

        # 4. Default branch (main) -> allows stop (exit 0)
        main_repo = make_repo(tmp / "main-only", "https://github.com/Artic0din/demo.git", "main")
        res_main = run_hook({"cwd": str(main_repo), "stop_hook_active": False}, {"PR_CLOSEOUT_GUARD_PR_JSON": str(open_pr)})
        assert res_main.returncode == 0, res_main.stderr

        # 5. Third-party repo -> allows stop (exit 0)
        third_repo = make_repo(tmp / "third", "https://github.com/kubernetes/kubernetes.git", "feat/upstream")
        res_third = run_hook({"cwd": str(third_repo), "stop_hook_active": False}, {"PR_CLOSEOUT_GUARD_PR_JSON": str(open_pr)})
        assert res_third.returncode == 0, res_third.stderr

        # 6. Own-repo feature branch with committed changes ahead of main and no PR yet -> blocks (exit 2)
        unpushed_repo = make_repo(tmp / "unpushed", "https://github.com/Artic0din/demo.git", "fix/code-hotspots-js-ts")
        (unpushed_repo / "fix.txt").write_text("fixed\n")
        git(unpushed_repo, "add", "fix.txt")
        git(unpushed_repo, "commit", "-m", "fix: hotspot")
        res_unpushed = run_hook({"cwd": str(unpushed_repo), "stop_hook_active": False}, {"PR_CLOSEOUT_GUARD_PR_JSON": "NONE"})
        assert res_unpushed.returncode == 2, res_unpushed.stderr
        assert "no PR open" in res_unpushed.stderr, res_unpushed.stderr

        # 7. Dirty work-in-progress branch with no PR yet -> allows stop (exit 0)
        (unpushed_repo / "wip.txt").write_text("wip\n")
        res_wip = run_hook({"cwd": str(unpushed_repo), "stop_hook_active": False}, {"PR_CLOSEOUT_GUARD_PR_JSON": "NONE"})
        assert res_wip.returncode == 0, res_wip.stderr
        (unpushed_repo / "wip.txt").unlink()

        # 8. gh failure / rate limit -> allows stop gracefully (exit 0)
        res_gh_err = run_hook({"cwd": str(unpushed_repo), "stop_hook_active": False}, {"PR_CLOSEOUT_GUARD_PR_JSON": "GH_ERROR"})
        assert res_gh_err.returncode == 0, res_gh_err.stderr

        # 9. PR_CLOSEOUT_GUARD_SKIP=1 -> allows stop (explicit local-only / do-not-merge)
        res_skip = run_hook({"cwd": str(unpushed_repo), "stop_hook_active": False}, {
            "PR_CLOSEOUT_GUARD_PR_JSON": "NONE",
            "PR_CLOSEOUT_GUARD_SKIP": "1",
        })
        assert res_skip.returncode == 0, res_skip.stderr

        # 10. Reused branch name with new commits beyond merged PR headRefOid -> does NOT tell agent to delete branch
        merged_old = tmp / "merged-old.json"
        merged_old.write_text(json.dumps({
            "number": 42,
            "state": "MERGED",
            "headRefName": "fix/code-hotspots-js-ts",
            "headRefOid": "0000000000000000000000000000000000000000",
            "mergeStateStatus": "UNKNOWN",
            "reviewThreads": {"nodes": []},
            "commits": {"nodes": []},
        }))
        res_reused = run_hook({"cwd": str(unpushed_repo), "stop_hook_active": False}, {"PR_CLOSEOUT_GUARD_PR_JSON": str(merged_old)})
        assert res_reused.returncode == 2, res_reused.stderr
        assert "new local commit" in res_reused.stderr and "delete local/remote branch" not in res_reused.stderr, res_reused.stderr

        # 11. Custom default branch (origin/HEAD -> develop) -> allows stop (exit 0)
        dev_repo = make_repo(tmp / "dev", "https://github.com/Artic0din/demo.git", "develop")
        dev_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(dev_repo), text=True, capture_output=True).stdout.strip()
        git(dev_repo, "update-ref", "refs/remotes/origin/develop", dev_head)
        git(dev_repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
        res_dev = run_hook({"cwd": str(dev_repo), "stop_hook_active": False}, {"PR_CLOSEOUT_GUARD_PR_JSON": "NONE"})
        assert res_dev.returncode == 0, res_dev.stderr

    print("PASS: pr-closeout-guard hook blocks unmerged/uncleaned own-repo PRs and respects all safety boundaries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
