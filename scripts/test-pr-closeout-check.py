#!/usr/bin/env python3
"""Offline synthetic tests for scripts/pr-closeout-check."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

SCRIPT = Path(__file__).resolve().with_name("pr-closeout-check")


def run(args: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(args, cwd=str(cwd) if cwd else None, text=True, capture_output=True, env=merged_env)


def git(cwd: Path, *args: str) -> str:
    res = run(["git", *args], cwd=cwd)
    assert res.returncode == 0, f"git {' '.join(args)} failed: {res.stderr}"
    return res.stdout.strip()


def make_repo(root: Path, remote_url: str = "https://github.com/Artic0din/demo.git") -> tuple[Path, Path]:
    bare = root / "remote.git"
    bare.mkdir(parents=True)
    git(bare, "init", "--bare", "-b", "main")

    repo = root / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test User")
    (repo / "README.md").write_text("hello\n")
    git(repo, "add", "README.md")
    git(repo, "commit", "-m", "initial")
    git(repo, "remote", "add", "origin", str(bare))
    git(repo, "push", "-u", "origin", "main")
    # Set a separate pushurl? No, keep origin pointing at bare for ls-remote/push, pass --repo in CLI.
    return repo, bare


def write_pr_json(path: Path, data: dict) -> Path:
    path.write_text(json.dumps(data))
    return path


def test_open_pr_gates() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        # 1. Unresolved thread blocks
        pr_unresolved = write_pr_json(tmp / "unresolved.json", {
            "number": 12,
            "state": "OPEN",
            "headRefName": "fix/foo",
            "headRefOid": "abc",
            "mergeStateStatus": "CLEAN",
            "reviewThreads": {"nodes": [{"isResolved": False, "isOutdated": False}]},
            "commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"nodes": [
                {"__typename": "CheckRun", "name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS"}
            ]}}}}]},
        })
        res = run([sys.executable, str(SCRIPT), "--repo", "Artic0din/demo", "--pr-json", str(pr_unresolved), "--no-remote", "--json"])
        assert res.returncode == 1, res.stdout + res.stderr
        payload = json.loads(res.stdout)
        assert any("unresolved review thread" in b for b in payload["blockers"]), payload

        # 2. BEHIND / DIRTY blocks
        pr_behind = write_pr_json(tmp / "behind.json", {
            "number": 13,
            "state": "OPEN",
            "headRefName": "fix/bar",
            "headRefOid": "def",
            "mergeStateStatus": "BEHIND",
            "reviewThreads": {"nodes": [{"isResolved": True, "isOutdated": False}]},
            "commits": {"nodes": []},
        })
        res = run([sys.executable, str(SCRIPT), "--repo", "Artic0din/demo", "--pr-json", str(pr_behind), "--no-remote", "--json"])
        assert res.returncode == 1, res.stdout + res.stderr
        payload = json.loads(res.stdout)
        assert any("BEHIND" in b for b in payload["blockers"]), payload

        # 3. Clean open own-repo PR still blocks until merged
        pr_ready = write_pr_json(tmp / "ready.json", {
            "number": 14,
            "state": "OPEN",
            "headRefName": "fix/ready",
            "headRefOid": "111",
            "mergeStateStatus": "CLEAN",
            "reviewThreads": {"nodes": [{"isResolved": True, "isOutdated": False}]},
            "commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"nodes": [
                {"__typename": "CheckRun", "name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS"}
            ]}}}}]},
        })
        res = run([sys.executable, str(SCRIPT), "--repo", "Artic0din/demo", "--pr-json", str(pr_ready), "--no-remote", "--json"])
        assert res.returncode == 1, res.stdout + res.stderr
        payload = json.loads(res.stdout)
        assert any("squash-merge" in b for b in payload["blockers"]), payload

        # 4. Same clean open PR on third-party repo PASSES (report-only, never auto-merge)
        res = run([sys.executable, str(SCRIPT), "--repo", "kubernetes/kubernetes", "--pr-json", str(pr_ready), "--no-remote", "--json"])
        assert res.returncode == 0, res.stdout + res.stderr
        payload = json.loads(res.stdout)
        assert payload["ok"] is True and payload["ownRepo"] is False, payload

        # 5. Failing CI blocks unless --quota-fallback is passed (on third-party ready check)
        pr_fail = write_pr_json(tmp / "fail.json", {
            "number": 15,
            "state": "OPEN",
            "headRefName": "fix/ci",
            "headRefOid": "222",
            "mergeStateStatus": "CLEAN",
            "reviewThreads": {"nodes": []},
            "commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"nodes": [
                {"__typename": "CheckRun", "name": "ci", "status": "COMPLETED", "conclusion": "FAILURE"}
            ]}}}}]},
        })
        res = run([sys.executable, str(SCRIPT), "--repo", "external/repo", "--pr-json", str(pr_fail), "--no-remote", "--json"])
        assert res.returncode == 1
        res_qf = run([sys.executable, str(SCRIPT), "--repo", "external/repo", "--pr-json", str(pr_fail), "--quota-fallback", "--no-remote", "--json"])
        assert res_qf.returncode == 0, res_qf.stdout + res_qf.stderr

        # 6. Draft PR and BLOCKED/UNSTABLE states block closeout
        pr_draft = write_pr_json(tmp / "draft.json", {
            "number": 16,
            "state": "OPEN",
            "isDraft": True,
            "headRefName": "fix/draft",
            "headRefOid": "333",
            "mergeStateStatus": "BLOCKED",
            "reviewThreads": {"nodes": []},
            "commits": {"nodes": []},
        })
        res_draft = run([sys.executable, str(SCRIPT), "--repo", "external/repo", "--pr-json", str(pr_draft), "--no-remote", "--json"])
        assert res_draft.returncode == 1, res_draft.stdout + res_draft.stderr
        payload = json.loads(res_draft.stdout)
        assert any("draft" in b for b in payload["blockers"]), payload
        assert any("BLOCKED" in b for b in payload["blockers"]), payload


def test_merged_cleanup_and_safety() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td).resolve()
        repo, _ = make_repo(tmp)
        scratch_root = tmp / "scratch"
        task_scratch = scratch_root / "claude" / "task-123"
        task_scratch.mkdir(parents=True)
        (task_scratch / "notes.txt").write_text("temp")

        # Create feature branch + worktree + push to origin
        wt_path = tmp / "worktrees" / "wt-feat"
        wt_path.parent.mkdir(parents=True)
        git(repo, "worktree", "add", "-b", "feat/demo", str(wt_path), "main")
        (wt_path / "feature.txt").write_text("v1\n")
        git(wt_path, "add", "feature.txt")
        git(wt_path, "commit", "-m", "feat: add feature")
        tip_sha = git(wt_path, "rev-parse", "HEAD")
        git(wt_path, "push", "-u", "origin", "feat/demo")

        pr_merged = write_pr_json(tmp / "merged.json", {
            "number": 20,
            "state": "MERGED",
            "headRefName": "feat/demo",
            "headRefOid": tip_sha,
            "mergeStateStatus": "UNKNOWN",
            "reviewThreads": {"nodes": []},
            "commits": {"nodes": []},
        })

        env = {"CANONICAL_SCRATCH_ROOT": str(scratch_root)}

        # 1. Safety: scratch outside canonical root -> exit 2
        outside = tmp / "outside-dir"
        outside.mkdir()
        res_bad = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
             "--branch", "feat/demo", "--pr-json", str(pr_merged), "--scratch", str(outside)],
            env=env,
        )
        assert res_bad.returncode == 2, res_bad.stdout + res_bad.stderr
        assert outside.exists()

        # 1b. Safety: OPEN PR with --apply MUST NOT delete task scratch or worktree
        pr_open = write_pr_json(tmp / "open.json", {
            "number": 20,
            "state": "OPEN",
            "headRefName": "feat/demo",
            "headRefOid": tip_sha,
            "mergeStateStatus": "CLEAN",
            "reviewThreads": {"nodes": []},
            "commits": {"nodes": []},
        })
        res_open_apply = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
             "--branch", "feat/demo", "--worktree", str(wt_path), "--scratch", str(task_scratch),
             "--pr-json", str(pr_open), "--no-remote", "--apply", "--json"],
            env=env,
        )
        assert res_open_apply.returncode == 1, res_open_apply.stdout + res_open_apply.stderr
        assert task_scratch.exists(), "OPEN PR --apply must not delete task scratch"
        assert wt_path.exists(), "OPEN PR --apply must not delete task worktree"

        # 1c. Safety: no PR state (--pr-json omitted, no remote gh) with --apply MUST NOT delete scratch or worktree
        res_nopr_apply = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo),
             "--branch", "feat/demo", "--worktree", str(wt_path), "--scratch", str(task_scratch),
             "--no-remote", "--apply", "--json"],
            env=env,
        )
        assert res_nopr_apply.returncode == 1, res_nopr_apply.stdout + res_nopr_apply.stderr
        assert task_scratch.exists(), "no-PR --apply must not delete task scratch"
        assert wt_path.exists(), "no-PR --apply must not delete unmerged worktree"

        # 1d. Safety: MERGED PR with missing/mismatched headRefOid MUST NOT delete scratch or worktree
        pr_mismatch = write_pr_json(tmp / "mismatch.json", {
            "number": 20,
            "state": "MERGED",
            "headRefName": "feat/demo",
            "headRefOid": "",
            "mergeStateStatus": "UNKNOWN",
            "reviewThreads": {"nodes": []},
            "commits": {"nodes": []},
        })
        res_mismatch = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
             "--branch", "feat/demo", "--worktree", str(wt_path), "--scratch", str(task_scratch),
             "--pr-json", str(pr_mismatch), "--no-remote", "--apply", "--json"],
            env=env,
        )
        assert res_mismatch.returncode == 1, res_mismatch.stdout + res_mismatch.stderr
        assert task_scratch.exists(), "mismatched/empty headRefOid must not delete task scratch"
        assert wt_path.exists(), "mismatched/empty headRefOid must not delete worktree"

        # 2. Safety: dirty worktree is NEVER deleted even with --apply, and task scratch is preserved too
        (wt_path / "untracked.txt").write_text("keep me\n")
        res_dirty = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
             "--branch", "feat/demo", "--worktree", str(wt_path), "--scratch", str(task_scratch),
             "--pr-json", str(pr_merged), "--no-remote", "--apply", "--json"],
            env=env,
        )
        assert res_dirty.returncode == 1, res_dirty.stdout + res_dirty.stderr
        assert wt_path.exists(), "dirty worktree must not be deleted"
        assert task_scratch.exists(), "task scratch must not be deleted when worktree is dirty"
        (wt_path / "untracked.txt").unlink()

        # 3. Check mode (without --apply) reports leftovers and exits 1
        res_check = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
             "--branch", "feat/demo", "--worktree", str(wt_path), "--scratch", str(task_scratch),
             "--pr-json", str(pr_merged), "--json"],
            env=env,
        )
        assert res_check.returncode == 1, res_check.stdout + res_check.stderr
        payload = json.loads(res_check.stdout)
        assert len(payload["blockers"]) == 4, payload  # scratch, worktree, local branch, remote branch

        # 4. Apply mode removes clean worktree, local branch, remote branch, and task scratch -> exits 0
        res_apply = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
             "--branch", "feat/demo", "--worktree", str(wt_path), "--scratch", str(task_scratch),
             "--pr-json", str(pr_merged), "--apply", "--json"],
            env=env,
        )
        assert res_apply.returncode == 0, res_apply.stdout + res_apply.stderr
        assert not wt_path.exists()
        assert not task_scratch.exists()
        assert run(["git", "show-ref", "--verify", "--quiet", "refs/heads/feat/demo"], cwd=repo).returncode != 0
        assert git(repo, "ls-remote", "--heads", "origin", "feat/demo") == ""

        # 5. Re-running check mode now passes with exit 0 (idempotent)
        res_clean = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
             "--branch", "feat/demo", "--worktree", str(wt_path), "--scratch", str(task_scratch),
             "--pr-json", str(pr_merged), "--json"],
            env=env,
        )
        assert res_clean.returncode == 0, res_clean.stdout + res_clean.stderr


        # 6. Remote lookup failure blocks closeout instead of passing silently
        git(repo, "remote", "set-url", "origin", str(tmp / "nonexistent-remote.git"))
        res_remote_err = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
             "--branch", "feat/demo", "--pr-json", str(pr_merged), "--json"],
            env=env,
        )
        assert res_remote_err.returncode == 1, res_remote_err.stdout + res_remote_err.stderr
        payload = json.loads(res_remote_err.stdout)
        assert any("failed to verify remote branch" in b for b in payload["blockers"]), payload

        # 7. Symlink scratch entry: --apply unlinks the symlink without deleting the target dir
        real_target = scratch_root / "claude" / "real-target"
        real_target.mkdir(parents=True)
        (real_target / "keep.txt").write_text("do not delete")
        link_scratch = scratch_root / "claude" / "link-task"
        link_scratch.symlink_to(real_target)
        res_link = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
             "--branch", "feat/demo", "--scratch", str(link_scratch),
             "--pr-json", str(pr_merged), "--no-remote", "--apply", "--json"],
            env=env,
        )
        assert res_link.returncode == 0, res_link.stdout + res_link.stderr
        assert not link_scratch.is_symlink(), "symlink scratch should be unlinked"
        assert (real_target / "keep.txt").exists(), "symlink target must NOT be deleted"

        # 8. Invoked from main without --branch: uses PR's headRefName instead of main
        git(repo, "branch", "feat/from-pr-json", "main")
        pr_from_main = write_pr_json(tmp / "from-main.json", {
            "number": 25,
            "state": "MERGED",
            "headRefName": "feat/from-pr-json",
            "headRefOid": git(repo, "rev-parse", "main"),
            "mergeStateStatus": "UNKNOWN",
            "reviewThreads": {"nodes": []},
            "commits": {"nodes": []},
        })
        res_from_main = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
             "--pr-json", str(pr_from_main), "--no-remote", "--json"],
            env=env,
        )
        assert res_from_main.returncode == 1, res_from_main.stdout + res_from_main.stderr
        payload_main = json.loads(res_from_main.stdout)
        assert payload_main["branch"] == "feat/from-pr-json", payload_main

        # 9. Cross-repo fork PR invoked from main: MUST NOT infer fork headRefName as a base-repo branch
        pr_fork_main = write_pr_json(tmp / "fork-main.json", {
            "number": 26,
            "state": "MERGED",
            "isCrossRepository": True,
            "headRefName": "feat/from-pr-json",
            "headRefOid": git(repo, "rev-parse", "main"),
            "mergeStateStatus": "UNKNOWN",
            "reviewThreads": {"nodes": []},
            "commits": {"nodes": []},
        })
        res_fork_main = run(
            [sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
             "--pr-json", str(pr_fork_main), "--no-remote", "--apply", "--json"],
            env=env,
        )
        assert res_fork_main.returncode == 0, res_fork_main.stdout + res_fork_main.stderr
        assert run(["git", "show-ref", "--verify", "--quiet", "refs/heads/feat/from-pr-json"], cwd=repo).returncode == 0


def test_select_branch_pr_skips_forks() -> None:
    import importlib.machinery, importlib.util
    loader = importlib.machinery.SourceFileLoader("pr_closeout_check_test_mod", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    nodes = [
        {"number": 99, "state": "OPEN", "isCrossRepository": True},
        {"number": 50, "state": "MERGED", "isCrossRepository": False},
        {"number": 51, "state": "OPEN", "isCrossRepository": False},
    ]
    picked = mod.select_branch_pr(nodes)
    assert picked is not None and picked["number"] == 51, picked
    assert mod.select_branch_pr([{"number": 99, "state": "OPEN", "isCrossRepository": True}]) is None


def test_unmerged_local_branch_refused() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td).resolve()
        repo, _ = make_repo(tmp)
        git(repo, "checkout", "-b", "feat/unmerged")
        (repo / "extra.txt").write_text("unmerged work\n")
        git(repo, "add", "extra.txt")
        git(repo, "commit", "-m", "wip")
        git(repo, "checkout", "main")

        pr_merged_other = write_pr_json(tmp / "merged-other.json", {
            "number": 21,
            "state": "MERGED",
            "headRefName": "feat/unmerged",
            "headRefOid": "0000000000000000000000000000000000000000",
            "mergeStateStatus": "UNKNOWN",
            "reviewThreads": {"nodes": []},
            "commits": {"nodes": []},
        })
        res = run([
            sys.executable, str(SCRIPT), "--cwd", str(repo), "--repo", "Artic0din/demo",
            "--branch", "feat/unmerged", "--pr-json", str(pr_merged_other),
            "--no-remote", "--apply", "--json",
        ])
        assert res.returncode == 1, res.stdout + res.stderr
        assert run(["git", "show-ref", "--verify", "--quiet", "refs/heads/feat/unmerged"], cwd=repo).returncode == 0


def main() -> int:
    test_open_pr_gates()
    test_merged_cleanup_and_safety()
    test_select_branch_pr_skips_forks()
    test_unmerged_local_branch_refused()
    print("PASS: pr-closeout-check verified all open-PR, third-party, safety, and post-merge cleanup cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
