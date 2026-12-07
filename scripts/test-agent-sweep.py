#!/usr/bin/env python3
"""Offline tests for scripts/agent-sweep against real throwaway Git repositories."""

from __future__ import annotations

from datetime import datetime, timezone
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import random
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

LOADER = importlib.machinery.SourceFileLoader("agent_sweep", str(Path(__file__).with_name("agent-sweep")))
SPEC = importlib.util.spec_from_loader("agent_sweep", LOADER)
assert SPEC
sweep_mod = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(sweep_mod)


def sh(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout.strip()


class AgentSweepTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.environ["AGENT_SWEEP_SKIP_SIMULATORS"] = "1"
        self.prev_t3_db = os.environ.get("AGENT_SWEEP_T3_DB")
        os.environ["AGENT_SWEEP_T3_DB"] = str(self.tmp / "statev2.sqlite")
        self.addCleanup(self._restore_t3_db)
        self.remote = self.tmp / "remote.git"
        sh(self.tmp, "git", "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.repo = self.tmp / "projects" / "app"
        self.repo.mkdir(parents=True)
        sh(self.repo, "git", "init", "-q", "-b", "main")
        sh(self.repo, "git", "remote", "add", "origin", str(self.remote))
        (self.repo / ".gitignore").write_text("node_modules/\n")
        self.commit("init")
        sh(self.repo, "git", "push", "-q", "-u", "origin", "main")
        sh(self.repo, "git", "remote", "set-head", "origin", "main")
        self.wts = self.tmp / "worktrees"
        self.wts.mkdir()
        fake = self.tmp / "fake-gh"
        # Answers only a merged-PR query, so a sweep asking for other states would see nothing.
        fake.write_text('#!/bin/sh\ncase "$*" in *"--state merged"*) printf \'[{"headRefOid":"%s","headRefName":"%s","headRepository":{"name":"app"},"headRepositoryOwner":{"login":"o"}}]\' "$(cat "$0.sha" 2>/dev/null)" "$(cat "$0.name" 2>/dev/null)";; *) echo "[]";; esac\n')
        fake.chmod(0o755)
        os.environ["AGENT_SWEEP_GH"] = str(fake)
        # GitHub-looking fetch URL so the PR lookup runs; pushes still go to the local bare repo.
        sh(self.repo, "git", "remote", "set-url", "origin", "https://github.com/o/app.git")
        sh(self.repo, "git", "remote", "set-url", "--push", "origin", str(self.remote))

    def _restore_t3_db(self) -> None:
        if self.prev_t3_db is None:
            os.environ.pop("AGENT_SWEEP_T3_DB", None)
        else:
            os.environ["AGENT_SWEEP_T3_DB"] = self.prev_t3_db

    def commit(self, msg: str, where: Path | None = None) -> str:
        where = where or self.repo
        (where / f"{msg}.txt").write_text(msg)
        sh(where, "git", "add", "-A")
        sh(where, "git", "commit", "-q", "-m", msg)
        return sh(where, "git", "rev-parse", "HEAD")

    def worktree(self, name: str) -> Path:
        wt = self.wts / name
        sh(self.repo, "git", "worktree", "add", "-q", "-b", name, str(wt), "main")
        return wt

    def run_sweep(self, apply: bool = False, days: int = 0) -> tuple[str, dict]:
        buf = io.StringIO()
        totals = sweep_mod.sweep([self.tmp / "projects", self.wts], apply, days, False, out=buf)
        return buf.getvalue(), totals

    def line(self, report: str, needle: str) -> str:
        hits = [l for l in report.splitlines() if needle in l]
        self.assertEqual(len(hits), 1, f"{needle!r} in:\n{report}")
        return hits[0]

    def age(self, wt: Path, days: int = 30) -> None:
        """Backdate a worktree's last commit and HEAD files so it looks idle."""
        old = time.time() - days * 86400
        os.environ["GIT_COMMITTER_DATE"] = "@%d" % old
        try:
            sh(wt, "git", "commit", "-q", "--amend", "--no-edit", "--date", "@%d" % old)
        finally:
            del os.environ["GIT_COMMITTER_DATE"]
        gitdir = Path(sh(wt, "git", "rev-parse", "--path-format=absolute", "--git-dir"))
        for f in (gitdir / "HEAD", gitdir / "logs" / "HEAD"):
            os.utime(f, (old, old))

    def test_verdicts_and_apply(self) -> None:
        merged = self.worktree("merged")
        self.commit("merged-work", merged)
        sh(self.repo, "git", "merge", "-q", "--ff-only", "merged")
        sh(self.repo, "git", "push", "-q", "origin", "main")

        dirty = self.worktree("dirty")
        (dirty / "scratch.txt").write_text("abandoned")

        unpushed = self.worktree("unpushed")
        self.commit("local-only", unpushed)

        squash = self.worktree("squash")
        tip = self.commit("squash-work", squash)
        sh(squash, "git", "push", "-q", "origin", "squash")
        Path(os.environ["AGENT_SWEEP_GH"] + ".sha").write_text(tip)
        Path(os.environ["AGENT_SWEEP_GH"] + ".name").write_text("squash")

        junk = self.worktree("junk")
        (junk / ".gitignore").write_text(".DS_Store\nnode_modules/\n.pytest_cache/\n*.xcodeproj/\n*.gen.ts\n.coverage\n")
        sh(junk, "git", "add", ".gitignore")
        sh(junk, "git", "commit", "-q", "-m", "ignore junk")
        (junk / ".DS_Store").write_text("x")
        for f in ("pkg/node_modules/dep/index.js", "pkg/.DS_Store", ".pytest_cache/v/cache",
                  "App.xcodeproj/project.pbxproj", "src/routeTree.gen.ts", ".coverage"):
            (junk / f).parent.mkdir(parents=True, exist_ok=True)
            (junk / f).write_text("x")

        sh(self.repo, "git", "branch", "old-merged", "main")
        sh(self.repo, "git", "branch", "unmerged", "unpushed")

        report, totals = self.run_sweep()
        self.assertIn("idle 0+ days (merged; merged)", self.line(report, str(merged)))
        self.assertIn("discards uncommitted changes", self.line(report, str(dirty)))
        self.assertIn("discards 1 unpushed commit(s)", self.line(report, str(unpushed)))
        self.assertIn("(squash; merged)", self.line(report, str(squash)))
        self.assertIn("\tremove\t", self.line(report, str(junk)))
        self.assertIn("app:old-merged", report)
        self.assertIn("not proven merged", self.line(report, "app:unmerged"))
        for still in (merged, dirty, squash, junk):
            self.assertTrue(still.exists(), f"report mode deleted {still}")
        self.assertEqual(totals["worktrees"], 5)

        self.run_sweep(apply=True)
        for gone in (merged, dirty, unpushed, squash, junk):
            self.assertFalse(gone.exists(), gone)
        branches = sh(self.repo, "git", "branch", "--format=%(refname:short)").split()
        for gone in ("merged", "dirty", "unpushed", "squash", "junk", "old-merged"):
            self.assertNotIn(gone, branches)
        for kept in ("main", "unmerged"):
            self.assertIn(kept, branches)

    def test_kept_idle_worktree_loses_node_modules(self) -> None:
        wt = self.worktree("has-secret")
        (wt / ".gitignore").write_text("*.env\nnode_modules/\n")
        sh(wt, "git", "add", ".gitignore")
        sh(wt, "git", "commit", "-q", "-m", "ignore env")
        self.age(wt)
        (wt / "local.env").write_text("TOKEN=x")
        (wt / "node_modules" / "pkg").mkdir(parents=True)
        report, _ = self.run_sweep(apply=True, days=14)
        self.assertIn("ignored file local.env", self.line(report, f"{wt}\t"))
        self.assertIn("reinstallable", self.line(report, str(wt / "node_modules")))
        self.assertTrue((wt / "local.env").exists())
        self.assertFalse((wt / "node_modules").exists())

    def test_review_guards(self) -> None:
        fresh = self.worktree("fresh")
        secret = self.worktree("secret")
        (secret / ".gitignore").write_text("*.env\nbuild\n")
        sh(secret, "git", "add", ".gitignore")
        sh(secret, "git", "commit", "-q", "-m", "ignore env")
        sh(self.repo, "git", "merge", "-q", "--ff-only", "secret")
        sh(self.repo, "git", "push", "-q", "origin", "main")
        (secret / "local.env").write_text("TOKEN=x")
        plain = self.worktree("plain-file")
        (plain / "build").write_text("not a folder")
        outside = self.tmp / "elsewhere" / "wt"
        sh(self.repo, "git", "worktree", "add", "-q", "-b", "outside", str(outside), "main")
        sh(self.repo, "git", "checkout", "-q", "-b", "feature")
        on_main = self.wts / "on-main"
        sh(self.repo, "git", "worktree", "add", "-q", str(on_main), "main")

        report, _ = self.run_sweep(apply=True, days=14)
        self.assertIn("active in the last 14 days", self.line(report, str(fresh)))
        report, _ = self.run_sweep(apply=True)
        self.assertIn("ignored file local.env", self.line(report, str(secret)))
        self.assertIn("\tremove\t", self.line(report, str(plain)))
        self.assertIn("outside the scanned folders", self.line(report, str(outside)))
        self.assertIn("default branch", self.line(report, str(on_main)))
        for wt in (secret, outside, on_main):
            self.assertTrue(wt.exists(), wt)
        self.assertFalse(plain.exists())
        self.assertTrue((secret / "local.env").exists())
        self.assertIn("main", sh(self.repo, "git", "branch", "--format=%(refname:short)").split())

    def test_nested_repo_and_submodule_are_kept(self) -> None:
        nested = self.worktree("nested")
        inner = nested / "vendor" / "inner"
        inner.mkdir(parents=True)
        sh(inner, "git", "init", "-q")
        (inner / ".gitignore").write_text("*.env\n")
        (inner / "s.env").write_text("TOKEN=x")
        subs = self.worktree("subs")
        (subs / ".gitmodules").write_text("")
        report, _ = self.run_sweep(apply=True)
        self.assertIn("nested repository vendor/inner", self.line(report, str(nested)))
        self.assertIn("has submodules", self.line(report, str(subs)))
        self.assertTrue((inner / "s.env").exists())
        self.assertTrue(subs.exists())

    def test_only_secret_looking_ignored_files_keep_a_worktree(self) -> None:
        # Untracked, so git reports the folder whole: Swift package checkouts are nested repositories.
        spm = self.worktree("spm")
        (spm / ".deriveddata/x/SourcePackages/checkouts/dep/.git").mkdir(parents=True)
        (spm / "iosApp/.spm-packages/checkouts/dep/.git").mkdir(parents=True)
        # Untracked work is discarded once idle; only an ignored secret inside it keeps the worktree.
        untracked_secret = self.worktree("untracked-secret")
        (untracked_secret / "notes").mkdir()
        (untracked_secret / "notes/todo.md").write_text("x")
        (untracked_secret / "notes/.gitignore").write_text(".env.local\n")
        (untracked_secret / "notes/.env.local").write_text("TOKEN=x")
        untracked_code = self.worktree("untracked-code")
        for f in ("src/keyboard.browser.test.ts", "tests/test_import_track_keys.py",
                  ".validation/venv313/lib/packaging/_tokenizer.py", ".validation/venv313/pyvenv.cfg"):
            (untracked_code / f).parent.mkdir(parents=True, exist_ok=True)
            (untracked_code / f).write_text("x")
        # Named like a virtual environment but a checkout with its own commits: kept.
        venv_repo = self.worktree("venv-repo")
        (venv_repo / "venv").mkdir()
        sh(venv_repo / "venv", "git", "init", "-q")
        self.commit("nested-work", venv_repo / "venv")
        # An ignore file the sweep can't read hides what it ignores, so the worktree is kept.
        hidden_rules = self.worktree("hidden-rules")
        (hidden_rules / "config").mkdir()
        (hidden_rules / "config/app.yml").write_text("x")
        (hidden_rules / "config/.env.local").write_text("TOKEN=x")
        (hidden_rules / "config/.gitignore").write_text(".env.local\n")
        (hidden_rules / "config/.gitignore").chmod(0)
        self.addCleanup(lambda: (hidden_rules / "config").is_dir() and (hidden_rules / "config/.gitignore").chmod(0o644))
        (self.tmp / "vault").mkdir()
        (self.tmp / "vault/env").write_text("TOKEN=x")
        (self.tmp / "vault").chmod(0)
        self.addCleanup((self.tmp / "vault").chmod, 0o755)
        (self.repo / ".gitignore").write_text("*\n!.gitignore\n!*.txt\n")
        self.commit("ignore-everything")
        sh(self.repo, "git", "push", "-q", "origin", "main")
        output = self.worktree("output")
        for f in ("build.log", "tsconfig.tsbuildinfo", ".t3/setup-done", "notes/decisions.tsv",
                  ".env.example", "config/kodus.env.sample", ".deriveddata/x/checkouts/dep/.git/HEAD",
                  "app/.venv314/lib/packaging/_tokenizer.py", "app/.venv314/pyvenv.cfg",
                  "venv313/lib/packaging/_tokenizer.py", "venv313/pyvenv.cfg",
                  "src/keyboard.css", "monkey.png"):
            (output / f).parent.mkdir(parents=True, exist_ok=True)
            (output / f).write_text("x")
        secrets = {}
        for f in (".env.local", "certs/push.pem", "deploy.key", ".npmrc", "config/api-token.json",
                  "service-credentials.yml", "vault/SECRET.txt.bak", "secrets/prod.yaml", "keys/gcp.json",
                  ".ssh/config", ".dev.vars", "service-account.json", "infra/terraform.tfvars", ".pgpass",
                  "id_dsa", "prod.env.bak", "terraform.tfstate.backup", ".venv-secrets/local.env",
                  "deploy-key.pem.example", "tls/server.crt", "outer/unreadable/data.bin", "wg/privatekey"):
            wt = self.worktree("s-" + f.replace("/", "-").replace(".", "-"))
            (wt / f).parent.mkdir(parents=True, exist_ok=True)
            (wt / f).write_text("x")
            secrets[f] = wt
        # An ignored secret symlink into a folder the sweep can't enter is judged by its name.
        linked = self.worktree("s-linked-env")
        (linked / ".env.local").symlink_to(self.tmp / "vault/env")
        secrets[".env.local symlink"] = linked
        locked = secrets["outer/unreadable/data.bin"] / "outer/unreadable"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o755)
        report, _ = self.run_sweep(apply=True)
        self.assertIn("\tremove\t", self.line(report, f"{output}\t"))
        self.assertFalse(output.exists())
        self.assertIn("\tremove\t", self.line(report, f"{spm}\t"))
        self.assertFalse(spm.exists())
        self.assertIn("could be secrets", self.line(report, f"{untracked_secret}\t"))
        self.assertTrue((untracked_secret / "notes/.env.local").exists())
        self.assertIn("\tremove\t", self.line(report, f"{untracked_code}\t"))
        self.assertFalse(untracked_code.exists())
        self.assertIn("nested repository venv", self.line(report, f"{venv_repo}\t"))
        self.assertIn("unreadable", self.line(report, f"{hidden_rules}\t"))
        self.assertTrue((hidden_rules / "config/.env.local").exists())
        for f, wt in secrets.items():
            self.assertRegex(self.line(report, f"{wt}\t"), r"\(could be secrets\)|unreadable", f)
            self.assertTrue(wt.exists(), f)

    def clone(self, where: Path) -> Path:
        sh(self.tmp, "git", "clone", "-q", str(self.remote), str(where))
        sh(where, "git", "remote", "set-url", "origin", "https://github.com/o/app.git")
        sh(where, "git", "remote", "set-url", "--push", "origin", str(self.remote))
        return where

    def test_clones_in_the_worktrees_folder_follow_worktree_rules(self) -> None:
        idle = self.clone(self.wts / "idle-clone")
        sh(idle, "git", "checkout", "-q", "-b", "wip")
        self.commit("local-only", idle)
        self.age(idle)
        landed = self.clone(self.wts / "landed-clone")
        sh(landed, "git", "checkout", "-q", "-b", "landed")
        tip = self.commit("landed-work", landed)
        sh(landed, "git", "push", "-q", "origin", "landed")
        Path(os.environ["AGENT_SWEEP_GH"] + ".sha").write_text(tip)
        Path(os.environ["AGENT_SWEEP_GH"] + ".name").write_text("landed")
        fresh = self.clone(self.wts / "fresh-clone")
        sh(fresh, "git", "checkout", "-q", "-b", "wip")
        self.commit("in-progress", fresh)
        untouched = self.clone(self.wts / "untouched-clone")
        secret = self.clone(self.wts / "secret-clone")
        (secret / ".git/info/exclude").write_text(".env.local\n")
        (secret / ".env.local").write_text("TOKEN=x")
        self.age(secret)
        host = self.clone(self.wts / "host-clone")
        sh(host, "git", "worktree", "add", "-q", "-b", "side", str(self.tmp / "side"), "main")
        self.age(host)
        # Its last worktree goes in this run; the clone waits for the next run, as report mode says.
        last_host = self.clone(self.wts / "last-host-clone")
        sh(last_host, "git", "checkout", "-q", "-b", "wip")
        self.commit("local-only", last_host)
        self.age(last_host)
        last_side = self.wts / "last-host-side"
        sh(last_host, "git", "worktree", "add", "-q", "-b", "side", str(last_side), "main")
        self.age(last_side)
        # Old HEAD, but a tracked file edited today.
        edited = self.clone(self.wts / "edited-clone")
        sh(edited, "git", "checkout", "-q", "-b", "wip")
        self.commit("local-only", edited)
        self.age(edited)
        (edited / "init.txt").write_text("edited today")
        # Landed and its remote branch deleted, but a local-only tag would be lost.
        tagged = self.clone(self.wts / "tagged-clone")
        sh(tagged, "git", "checkout", "-q", "-b", "tagged")
        tagged_tip = self.commit("tagged-work", tagged)
        sh(tagged, "git", "push", "-q", "-u", "origin", "tagged")
        sh(tagged, "git", "push", "-q", "origin", "tagged:main")
        sh(tagged, "git", "push", "-q", "origin", "--delete", "tagged")
        sh(tagged, "git", "update-ref", "refs/remotes/origin/main", tagged_tip)
        sh(tagged, "git", "update-ref", "-d", "refs/remotes/origin/tagged")
        sh(tagged, "git", "tag", "-a", "v1", "-m", "release")
        checkout = self.clone(self.tmp / "projects" / "checkout")
        sh(checkout, "git", "checkout", "-q", "-b", "wip")
        self.commit("local-only", checkout)
        self.age(checkout)
        # A T3 project folder: its threads record no worktreePath, so only the project marks it as in use.
        t3_project = self.clone(self.wts / "t3-project")
        sh(t3_project, "git", "checkout", "-q", "-b", "wip")
        self.commit("local-only", t3_project)
        self.age(t3_project)
        con = sqlite3.connect(os.environ["AGENT_SWEEP_T3_DB"])
        con.execute("CREATE TABLE orchestration_v2_projection_threads (updated_at TEXT NOT NULL, deleted_at TEXT, payload_json TEXT NOT NULL)")
        con.execute("CREATE TABLE projection_projects (project_id TEXT, workspace_root TEXT, deleted_at TEXT)")
        con.execute("INSERT INTO projection_projects VALUES ('p-clone', ?, NULL)", (str(t3_project),))
        con.commit()
        con.close()

        buf = io.StringIO()
        sweep_mod.sweep([self.tmp / "projects", self.wts], True, 10, False, out=buf, clone_roots=[self.wts])
        report = buf.getvalue()
        self.assertIn("discards 1 unpushed commit(s)", self.line(report, f"{idle}\t"))
        self.assertIn("\tremove\t", self.line(report, f"{landed}\t"))
        self.assertIn("active in the last 10 days", self.line(report, f"{fresh}\t"))
        self.assertIn("active in the last 10 days", self.line(report, f"{untouched}\t"))
        self.assertIn("could be secrets", self.line(report, f"{secret}\t"))
        self.assertIn("hosts 1 worktree(s)", self.line(report, f"{host}\t"))
        self.assertNotIn(str(checkout), report)
        self.assertIn("T3 project folder", self.line(report, f"{t3_project}\t"))
        self.assertIn("\tremove\t", self.line(report, f"{last_side}\t"))
        self.assertIn("hosts 1 worktree(s)", self.line(report, f"{last_host}\t"))
        self.assertIn("active in the last 10 days", self.line(report, f"{edited}\t"))
        self.assertIn("active in the last 10 days", self.line(report, f"{tagged}\t"))
        for gone in (idle, landed):
            self.assertFalse(gone.exists(), gone)
        for kept in (fresh, untouched, secret, host, checkout, t3_project, last_host, edited, tagged):
            self.assertTrue(kept.exists(), kept)

    def landed_clone(self) -> Path:
        landed = self.clone(self.wts / "landed-clone")
        sh(landed, "git", "checkout", "-q", "-b", "landed")
        tip = self.commit("landed-work", landed)
        sh(landed, "git", "push", "-q", "origin", "landed")
        Path(os.environ["AGENT_SWEEP_GH"] + ".sha").write_text(tip)
        Path(os.environ["AGENT_SWEEP_GH"] + ".name").write_text("landed")
        return landed

    def test_clone_edited_during_the_final_tag_lookup_is_kept(self) -> None:
        landed = self.landed_clone()
        real, calls = sweep_mod.tags_on_remote, []

        def slow_origin(path):
            # An editor saves a tracked file while origin answers the final tag lookup.
            if calls:
                (landed / "init.txt").write_text("saved mid-lookup")
            calls.append(path)
            return real(path)
        sweep_mod.tags_on_remote = slow_origin
        self.addCleanup(setattr, sweep_mod, "tags_on_remote", real)
        buf = io.StringIO()
        sweep_mod.sweep([self.wts], True, 10, False, out=buf, clone_roots=[self.wts])
        self.assertIn("\terror\t", self.line(buf.getvalue(), f"{landed}\tchanged during the sweep"))
        self.assertTrue(landed.exists())

    def test_tag_lookup_timeout_keeps_the_clone_and_the_sweep_going(self) -> None:
        landed = self.landed_clone()
        sh(landed, "git", "tag", "v1")
        real = sweep_mod.run

        def stalled(args, *rest, **kw):
            if "ls-remote" in args:
                raise subprocess.TimeoutExpired(args, kw.get("timeout", 0))
            return real(args, *rest, **kw)
        sweep_mod.run = stalled
        self.addCleanup(setattr, sweep_mod, "run", real)
        buf = io.StringIO()
        sweep_mod.sweep([self.wts], True, 10, False, out=buf, clone_roots=[self.wts])
        self.assertIn("\tkeep\t", self.line(buf.getvalue(), f"{landed}\t"))
        self.assertTrue(landed.exists())

    def test_unused_derived_data_removed(self) -> None:
        dd = self.tmp / "DerivedData"
        old, used = dd / "Old-abc", dd / "Used-def"
        deep = dd / "Deep-ghi"
        for f in (old / "Build/Products/app", old / "Logs/Build/a.xcactivitylog", used / "Build/Products/app",
                  deep / "Build/Intermediates.noindex/App.build/Objects/main.o"):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("x")
        stamp = time.time() - 8 * 86400
        for root, dirs, files in os.walk(old):
            for name in dirs + files:
                os.utime(Path(root) / name, (stamp, stamp))
        os.utime(old, (stamp, stamp))
        # Old everywhere except a build log added this week two levels down.
        for root, dirs, files in os.walk(used):
            for name in dirs + files:
                os.utime(Path(root) / name, (stamp, stamp))
        os.utime(used, (stamp, stamp))
        (used / "Logs/Build").mkdir(parents=True)
        os.utime(used / "Logs", (stamp, stamp))
        # Old everywhere except an object file a build rewrote this week, five levels down.
        for root, dirs, files in os.walk(deep):
            for name in dirs:
                os.utime(Path(root) / name, (stamp, stamp))
        os.utime(deep, (stamp, stamp))
        buf = io.StringIO()
        sweep_mod.sweep([self.wts], True, 10, False, out=buf, derived_data=dd)
        self.assertIn("unused 7+ days", self.line(buf.getvalue(), str(old)))
        self.assertFalse(old.exists())
        self.assertTrue(used.exists())
        self.assertTrue(deep.exists())

    def test_unreadable_derived_data_does_not_stop_the_sweep(self) -> None:
        dd = self.tmp / "DerivedData"
        dd.mkdir()
        dd.chmod(0)
        self.addCleanup(dd.chmod, 0o755)
        buf = io.StringIO()
        sweep_mod.sweep([self.wts], True, 10, False, out=buf, derived_data=dd)
        self.assertIn("\terror\t", self.line(buf.getvalue(), str(dd)))

    def test_clone_changed_during_the_sweep_is_kept(self) -> None:
        racing = self.clone(self.wts / "racing-clone")
        sh(racing, "git", "checkout", "-q", "-b", "wip")
        self.commit("local-only", racing)
        self.age(racing)
        old = time.time() - 30 * 86400
        (racing / "init.txt").write_text("old edit")
        os.utime(racing / "init.txt", (old, old))
        real, calls = sweep_mod.clone_verdict, []

        def verdict(path, *args):
            # A writer deletes a tracked file between the first check and removal: no new mtime, new status.
            if calls:
                (racing / "local-only.txt").unlink()
            calls.append(path)
            return real(path, *args)
        sweep_mod.clone_verdict = verdict
        self.addCleanup(setattr, sweep_mod, "clone_verdict", real)
        buf = io.StringIO()
        sweep_mod.sweep([self.wts], True, 10, False, out=buf, clone_roots=[self.wts])
        self.assertIn("\terror\t", self.line(buf.getvalue(), f"{racing}\tchanged during the sweep"))
        self.assertTrue(racing.exists())

    def test_scratch_has_its_own_idle_window(self) -> None:
        scratch = self.tmp / "scratch"
        entry = scratch / "claude" / "five-days-old"
        entry.mkdir(parents=True)
        (entry / "x").write_text("x")
        stamp = time.time() - 5 * 86400
        for p in (entry / "x", entry):
            os.utime(p, (stamp, stamp))
        sweep_mod.sweep([self.wts], True, 10, False, out=io.StringIO(), scratch=scratch)
        self.assertTrue(entry.exists())
        sweep_mod.sweep([self.wts], True, 10, False, out=io.StringIO(), scratch=scratch, scratch_days=3)
        self.assertFalse(entry.exists())

    def test_missing_outside_worktree_is_not_pruned(self) -> None:
        outside = self.tmp / "elsewhere" / "gone"
        sh(self.repo, "git", "worktree", "add", "-q", "-b", "gone", str(outside), "main")
        shutil.rmtree(outside)
        report, _ = self.run_sweep(apply=True)
        self.assertIn("outside the scanned folders", self.line(report, str(outside)))
        self.assertIn(str(outside), sh(self.repo, "git", "worktree", "list"))

    def test_scratch_idle_entries_removed(self) -> None:
        scratch = self.tmp / "scratch"
        old = time.time() - 30 * 86400
        stale = scratch / "t3" / "stale-job"
        fresh = scratch / "t3" / "fresh-job"
        snoozed_scratch = scratch / "t3" / "snoozed-job"
        reg_proj = scratch / "t3" / "registered-proj"
        nested = scratch / "claude" / "claude-501" / "proj"
        for f in (stale / "out.png", fresh / "out.png", snoozed_scratch / "notes.md", reg_proj / "f.txt",
                  nested / "old-session" / "x", nested / "new-session" / "y"):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("x")
        for p in (stale / "out.png", stale, snoozed_scratch / "notes.md", snoozed_scratch,
                  reg_proj / "f.txt", reg_proj, nested / "old-session" / "x", nested / "old-session"):
            os.utime(p, (old, old))
        future_iso = datetime.fromtimestamp(time.time() + 5 * 86400, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        stale_iso = datetime.fromtimestamp(old, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        con = sqlite3.connect(os.environ["AGENT_SWEEP_T3_DB"])
        con.execute("CREATE TABLE orchestration_v2_projection_threads (updated_at TEXT NOT NULL, deleted_at TEXT, payload_json TEXT NOT NULL)")
        con.execute("CREATE TABLE projection_projects (project_id TEXT, workspace_root TEXT, deleted_at TEXT)")
        con.execute("INSERT INTO projection_projects VALUES ('p-reg', ?, NULL)", (str(reg_proj),))
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES (?, NULL, ?)",
            (stale_iso, json.dumps({"worktreePath": str(snoozed_scratch), "updatedAt": stale_iso, "snoozedUntil": future_iso})),
        )
        con.commit()
        con.close()
        buf = io.StringIO()
        sweep_mod.sweep([self.wts], False, 14, False, out=buf, scratch=scratch)
        self.assertIn("\tremove\t", self.line(buf.getvalue(), str(stale)))
        self.assertIn("\tremove\t", self.line(buf.getvalue(), str(nested / "old-session")))
        self.assertTrue(stale.exists(), "report mode deleted scratch")
        sweep_mod.sweep([self.wts], True, 14, False, out=io.StringIO(), scratch=scratch)
        self.assertFalse(stale.exists())
        self.assertFalse((nested / "old-session").exists())
        for kept in (fresh, snoozed_scratch, reg_proj, nested / "new-session"):
            self.assertTrue(kept.exists(), kept)

    def test_jobs_follow_their_lock_not_their_age(self) -> None:
        scratch = self.tmp / "scratch"
        jobs = scratch / "agent-job"
        old = time.time() - 30 * 86400

        def job(name: str) -> Path:
            d = jobs / name
            (d / "tmp").mkdir(parents=True)
            (d / "tmp" / "out").write_text("x")
            (d / "job.lock").write_text("")
            (d / "job.json").write_text(json.dumps({"id": name, "colima_profile": None}))
            return d
        dead_fresh, dead_old, running = job("dead-fresh"), job("dead-old"), job("running")
        for d in (dead_old, running):
            for f in (d / "tmp" / "out", d / "tmp", d / "job.json", d / "job.lock", d):
                os.utime(f, (old, old))
        held = os.open(running / "job.lock", os.O_RDWR)
        self.addCleanup(os.close, held)
        fcntl.flock(held, fcntl.LOCK_EX)
        derived = scratch / "xcode" / "App-12345678" / "DerivedData" / "Build"
        derived.mkdir(parents=True)
        for f in (derived, derived.parent, derived.parent.parent):
            os.utime(f, (old, old))
        buf = io.StringIO()
        totals = sweep_mod.sweep([self.wts], False, 14, False, out=buf, scratch=scratch)
        self.assertEqual(totals["jobs"], 2)
        self.assertIn("job is running", self.line(buf.getvalue(), str(running)))
        self.assertTrue(dead_old.exists(), "report mode removed a job")
        sweep_mod.sweep([self.wts], True, 14, False, out=io.StringIO(), scratch=scratch)
        self.assertFalse(dead_fresh.exists())
        self.assertFalse(dead_old.exists())
        self.assertTrue((running / "tmp" / "out").exists(), "idle running job was removed")
        self.assertFalse((scratch / "xcode" / "App-12345678").exists(), "idle DerivedData scratch kept")

    def test_worktree_reached_through_link_counts_as_inside(self) -> None:
        app_dir = self.tmp / "app-folder"
        linked = app_dir / "via-link"
        sh(self.repo, "git", "worktree", "add", "-q", "-b", "via-link", str(linked), "main")
        shutil.move(str(linked), str(self.wts / "via-link"))
        app_dir.rmdir()
        app_dir.symlink_to(self.wts)
        report, _ = self.run_sweep(apply=True)
        self.assertIn("\tremove\t", self.line(report, str(linked)))
        self.assertFalse((self.wts / "via-link").exists())

    def test_removes_worktrees_when_main_checkout_is_outside_roots(self) -> None:
        first, second = self.worktree("first"), self.worktree("second")
        real = sweep_mod.find_repos
        sweep_mod.find_repos = lambda roots: [first]
        self.addCleanup(setattr, sweep_mod, "find_repos", real)
        buf = io.StringIO()
        sweep_mod.sweep([self.wts], True, 0, False, out=buf)
        self.assertNotIn("\terror\t", buf.getvalue())
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())

    def test_merged_worktree_removed_even_when_fresh(self) -> None:
        done = self.worktree("done-today")
        tip = self.commit("finished", done)
        Path(os.environ["AGENT_SWEEP_GH"] + ".sha").write_text(tip)
        Path(os.environ["AGENT_SWEEP_GH"] + ".name").write_text("done-today")
        stacked = self.wts / "stacked"
        sh(self.repo, "git", "worktree", "add", "-q", "-b", "stacked", str(stacked), tip)
        gone = self.worktree("branch-deleted")
        self.commit("landed", gone)
        sh(gone, "git", "push", "-q", "-u", "origin", "branch-deleted")
        sh(self.repo, "git", "merge", "-q", "--ff-only", "branch-deleted")
        inherited = self.wts / "inherited"
        sh(self.repo, "git", "worktree", "add", "-q", "--track", "-b", "inherited", str(inherited), "origin/branch-deleted")
        dirty = self.worktree("finished-but-editing")
        self.commit("pr-work", dirty)
        sh(dirty, "git", "push", "-q", str(self.remote), "finished-but-editing:finished-but-editing")
        sh(self.repo, "git", "fetch", "-q", str(self.remote), "+refs/heads/*:refs/remotes/origin/*")
        sh(dirty, "git", "branch", "-q", "--set-upstream-to=origin/finished-but-editing")
        sh(self.repo, "git", "merge", "-q", "--ff-only", "finished-but-editing")
        sh(self.repo, "git", "push", "-q", "origin", "main", ":branch-deleted", ":finished-but-editing")
        sh(self.repo, "git", "fetch", "-q", "--prune", str(self.remote), "+refs/heads/*:refs/remotes/origin/*")
        (dirty / "notes.txt").write_text("wip")
        fresh = self.worktree("just-started")
        fresh_gone = self.worktree("pushed-then-deleted")
        sh(fresh_gone, "git", "push", "-q", "-u", "origin", "pushed-then-deleted")
        sh(self.repo, "git", "push", "-q", "origin", ":pushed-then-deleted")
        sh(self.repo, "git", "fetch", "-q", "--prune", str(self.remote), "+refs/heads/*:refs/remotes/origin/*")
        report, _ = self.run_sweep(apply=True, days=5)
        self.assertIn("merged (done-today; merged)", self.line(report, str(done)))
        self.assertIn("merged (branch-deleted; merged)", self.line(report, str(gone)))
        for kept in (fresh, fresh_gone, dirty, stacked, inherited):
            self.assertIn("active in the last 5 days", self.line(report, f"{kept}\t"))
            self.assertTrue(kept.exists(), kept)
        self.assertFalse(done.exists())
        self.assertFalse(gone.exists())

    def test_failed_fetch_keeps_merged_branch(self) -> None:
        sh(self.repo, "git", "branch", "also-merged", "main")
        sh(self.repo, "git", "remote", "set-url", "origin", str(self.tmp / "missing.git"))
        buf = io.StringIO()
        sweep_mod.sweep([self.wts, self.tmp / "projects"], True, 0, True, out=buf)
        self.assertIn("not proven merged", self.line(buf.getvalue(), "app:also-merged"))
        self.assertIn("also-merged", sh(self.repo, "git", "branch", "--format=%(refname:short)").split())

    def test_gh_failure_keeps_unproven_squash_branch(self) -> None:
        sh(self.repo, "git", "checkout", "-q", "-b", "maybe")
        tip = self.commit("maybe-work")
        sh(self.repo, "git", "push", "-q", "origin", "maybe")
        sh(self.repo, "git", "checkout", "-q", "main")
        Path(os.environ["AGENT_SWEEP_GH"] + ".sha").write_text(tip)
        os.environ["AGENT_SWEEP_GH"] = "/nonexistent/gh"
        report, _ = self.run_sweep(apply=True)
        self.assertIn("merged-PR lookup failed", self.line(report, "github\twarning"))
        self.assertIn("not proven merged", self.line(report, "app:maybe"))
        self.assertIn("maybe", sh(self.repo, "git", "branch", "--format=%(refname:short)").split())

    def test_default_idle_days_and_t3_holds_preserve_active_worktrees(self) -> None:
        self.assertEqual(sweep_mod.DEFAULT_IDLE_DAYS, 10)
        snoozed = self.worktree("snoozed-six-days")
        self.commit("wip-snoozed", snoozed)
        self.age(snoozed, days=6)

        t3_active = self.worktree("git-old-t3-recent")
        self.commit("wip-t3-active", t3_active)
        self.age(t3_active, days=15)

        merged_snoozed = self.worktree("merged-but-snoozed")
        self.commit("merged-snoozed-work", merged_snoozed)
        sh(merged_snoozed, "git", "push", "-q", "-u", "origin", "merged-but-snoozed")
        sh(self.repo, "git", "merge", "-q", "--ff-only", "merged-but-snoozed")
        sh(self.repo, "git", "push", "-q", "origin", "main", ":merged-but-snoozed")
        sh(self.repo, "git", "fetch", "-q", "--prune", str(self.remote), "+refs/heads/*:refs/remotes/origin/*")

        pending_wf = self.worktree("merged-pending-launch-wf")
        self.commit("wf-work", pending_wf)
        sh(pending_wf, "git", "push", "-q", "-u", "origin", "merged-pending-launch-wf")
        sh(self.repo, "git", "merge", "-q", "--ff-only", "merged-pending-launch-wf")
        sh(self.repo, "git", "push", "-q", "origin", "main", ":merged-pending-launch-wf")
        sh(self.repo, "git", "fetch", "-q", "--prune", str(self.remote), "+refs/heads/*:refs/remotes/origin/*")

        sub_child = self.worktree("subagent-pending-delivery")
        self.commit("subchild-work", sub_child)
        self.age(sub_child, days=15)

        lineage_child = self.worktree("subagent-running-lineage-parent")
        self.commit("lineage-work", lineage_child)
        self.age(lineage_child, days=15)

        runtime_req_wt = self.worktree("pending-runtime-request")
        self.commit("runtime-req-work", runtime_req_wt)
        self.age(runtime_req_wt, days=15)

        tf_primary = self.worktree("tf-primary")
        self.commit("tf-primary-work", tf_primary)
        self.age(tf_primary, days=15)
        tf_companion = self.worktree("tf-companion")
        self.commit("tf-companion-work", tf_companion)
        self.age(tf_companion, days=15)

        expired = self.worktree("expired-eleven-days")
        self.commit("wip-expired", expired)
        self.age(expired, days=11)

        recent_iso = datetime.fromtimestamp(time.time() - 2 * 86400, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        stale_iso = datetime.fromtimestamp(time.time() - 12 * 86400, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        future_iso = datetime.fromtimestamp(time.time() + 3 * 86400, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        db_special = self.tmp / "t3?state#v2.sqlite"
        os.environ["AGENT_SWEEP_T3_DB"] = str(db_special)
        con = sqlite3.connect(str(db_special))
        con.execute("CREATE TABLE orchestration_v2_projection_threads (thread_id TEXT, updated_at TEXT NOT NULL, deleted_at TEXT, payload_json TEXT NOT NULL)")
        con.execute("CREATE TABLE orchestration_v2_projection_runs (thread_id TEXT, status TEXT)")
        con.execute("CREATE TABLE orchestration_v2_projection_runtime_requests (thread_id TEXT, status TEXT, resolved_at TEXT)")
        con.execute("CREATE TABLE orchestration_v2_projection_subagents (thread_id TEXT, child_thread_id TEXT, completion_delivery_state TEXT)")
        con.execute("CREATE TABLE orchestration_v2_thread_launch_workflows (worktree_path TEXT, status TEXT, updated_at TEXT)")
        con.execute("CREATE TABLE task_folders (root TEXT, real_root TEXT, project_path TEXT, repositories_json TEXT)")
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES ('t-recent', ?, NULL, ?)",
            (recent_iso, json.dumps({"id": "t-recent", "worktreePath": str(t3_active), "updatedAt": recent_iso})),
        )
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES ('t-msnooze', ?, NULL, ?)",
            (stale_iso, json.dumps({"id": "t-msnooze", "worktreePath": str(merged_snoozed), "updatedAt": stale_iso, "snoozedUntil": future_iso})),
        )
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES ('t-staleparent', ?, NULL, ?)",
            (stale_iso, json.dumps({"id": "t-staleparent", "worktreePath": str(self.repo), "updatedAt": stale_iso})),
        )
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES ('t-subchild', ?, NULL, ?)",
            (stale_iso, json.dumps({"id": "t-subchild", "parentThreadId": "t-staleparent", "worktreePath": str(sub_child), "updatedAt": stale_iso})),
        )
        con.execute("INSERT INTO orchestration_v2_projection_subagents VALUES ('t-staleparent', 't-subchild', 'pending')")
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES ('t-runparent', ?, NULL, ?)",
            (stale_iso, json.dumps({"id": "t-runparent", "worktreePath": str(self.repo), "updatedAt": stale_iso})),
        )
        con.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('t-runparent', 'running')")
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES ('t-lineagechild', ?, NULL, ?)",
            (stale_iso, json.dumps({"id": "t-lineagechild", "lineage": {"parentThreadId": "t-runparent"}, "worktreePath": str(lineage_child), "updatedAt": stale_iso})),
        )
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES ('t-rtreq', ?, NULL, ?)",
            (stale_iso, json.dumps({"id": "t-rtreq", "worktreePath": str(runtime_req_wt), "updatedAt": stale_iso})),
        )
        con.execute("INSERT INTO orchestration_v2_projection_runtime_requests VALUES ('t-rtreq', 'pending', NULL)")
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES ('t-tf', ?, NULL, ?)",
            (recent_iso, json.dumps({"id": "t-tf", "worktreePath": str(tf_primary), "updatedAt": recent_iso})),
        )
        con.execute(
            "INSERT INTO task_folders VALUES (?, ?, ?, ?)",
            (str(tf_primary), str(tf_primary.resolve()), str(tf_primary), json.dumps([{"worktreePath": str(tf_companion)}])),
        )
        con.execute(
            "INSERT INTO orchestration_v2_thread_launch_workflows VALUES (?, 'running', ?)",
            (str(pending_wf), stale_iso),
        )
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES ('t-exp', ?, NULL, ?)",
            (stale_iso, json.dumps({"id": "t-exp", "worktreePath": str(expired), "updatedAt": stale_iso})),
        )
        con.commit()
        con.close()

        rc = sweep_mod.main(["--apply", "--no-fetch", str(self.tmp / "projects"), str(self.wts)])
        self.assertEqual(rc, 0)
        for kept in (snoozed, t3_active, merged_snoozed, pending_wf, sub_child, lineage_child, runtime_req_wt, tf_primary, tf_companion):
            self.assertTrue(kept.exists(), kept)
        self.assertFalse(expired.exists())

    def test_recheck_after_sizing_keeps_newly_snoozed_or_edited_worktree(self) -> None:
        raced = self.worktree("snoozed-during-sizing")
        self.commit("raced-work", raced)
        self.age(raced, days=15)
        stale_iso = datetime.fromtimestamp(time.time() - 15 * 86400, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        future_iso = datetime.fromtimestamp(time.time() + 2 * 86400, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        db = Path(os.environ["AGENT_SWEEP_T3_DB"])
        con = sqlite3.connect(str(db))
        con.execute("CREATE TABLE orchestration_v2_projection_threads (updated_at TEXT NOT NULL, deleted_at TEXT, payload_json TEXT NOT NULL)")
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES (?, NULL, ?)",
            (stale_iso, json.dumps({"worktreePath": str(raced), "updatedAt": stale_iso})),
        )
        con.commit()
        con.close()

        edited = self.worktree("edited-during-sizing")
        self.commit("edited-work", edited)
        self.age(edited, days=15)

        orig_size_kb = sweep_mod.size_kb

        def snooze_or_edit_during_size(p: Path) -> int:
            res = orig_size_kb(p)
            if p == raced:
                c2 = sqlite3.connect(str(db))
                c2.execute(
                    "INSERT INTO orchestration_v2_projection_threads VALUES (?, NULL, ?)",
                    (stale_iso, json.dumps({"worktreePath": str(raced), "updatedAt": stale_iso, "snoozedUntil": future_iso})),
                )
                c2.commit()
                c2.close()
            elif p == edited:
                (edited / "unsaved.txt").write_text("fresh-edit\n")
            return res

        sweep_mod.size_kb = snooze_or_edit_during_size
        try:
            report, _ = self.run_sweep(apply=True, days=10)
        finally:
            sweep_mod.size_kb = orig_size_kb
        self.assertIn("active in the last 10 days", self.line(report, f"{raced}\t"))
        self.assertIn("active in the last 10 days", self.line(report, f"{edited}\t"))
        self.assertTrue(raced.exists())
        self.assertEqual((edited / "unsaved.txt").read_text(), "fresh-edit\n")

    def test_unreadable_t3_db_fails_closed_and_keeps_unmerged_worktree(self) -> None:
        risky = self.worktree("snoozed-with-corrupt-db")
        self.commit("unpushed-commit", risky)
        self.age(risky, days=15)
        (risky / "dirty.txt").write_text("unsaved")
        (risky / "node_modules" / "pkg").mkdir(parents=True)
        db = Path(os.environ["AGENT_SWEEP_T3_DB"])

        db.write_bytes(b"corrupt sqlite header")
        report, _ = self.run_sweep(apply=True, days=10)
        self.assertIn("T3 thread activity could not be checked", self.line(report, "t3\twarning"))
        self.assertIn("T3 thread activity could not be checked", self.line(report, f"{risky}\t"))
        self.assertTrue(risky.exists())
        self.assertTrue((risky / "node_modules").exists())

        db.unlink()
        con = sqlite3.connect(str(db))
        con.execute("CREATE TABLE orchestration_v2_projection_threads (thread_id TEXT PRIMARY KEY, updated_at TEXT NOT NULL)")
        con.commit()
        con.close()
        report, _ = self.run_sweep(apply=True, days=10)
        self.assertIn("T3 thread activity could not be checked", self.line(report, "t3\twarning"))
        self.assertTrue(risky.exists())

        db.unlink()
        con = sqlite3.connect(str(db))
        con.execute("CREATE TABLE orchestration_v2_projection_threads (updated_at TEXT NOT NULL, deleted_at TEXT, payload_json TEXT NOT NULL)")
        con.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES (?, NULL, ?)",
            ("2026-01-01T00:00:00Z", json.dumps({"worktreePath": str(risky), "updatedAt": "2026-01-01T00:00:00Z", "snoozedUntil": "not-an-iso-date"})),
        )
        con.commit()
        con.close()
        report, _ = self.run_sweep(apply=True, days=10)
        self.assertIn("T3 thread activity could not be checked", self.line(report, "t3\twarning"))
        self.assertTrue(risky.exists())

    def test_dirty_worktree_with_recent_uncommitted_edit_is_kept(self) -> None:
        wt = self.worktree("old-branch-fresh-edit")
        self.commit("old-work", wt)
        self.age(wt, days=15)
        (wt / "init.txt").write_text("edited just now")
        report, _ = self.run_sweep(apply=True, days=10)
        self.assertIn("active in the last 10 days", self.line(report, f"{wt}\t"))
        self.assertTrue(wt.exists())
        self.assertEqual((wt / "init.txt").read_text(), "edited just now")

    def test_dirty_worktree_with_recent_tracked_deletion_is_kept(self) -> None:
        wt = self.worktree("old-branch-fresh-delete")
        (wt / "nested").mkdir()
        (wt / "nested" / "gone.txt").write_text("bye")
        sh(wt, "git", "add", "-A")
        sh(wt, "git", "commit", "-q", "-m", "add nested")
        self.age(wt, days=15)
        old = time.time() - 15 * 86400
        for p in (wt / "nested" / "gone.txt", wt / "nested", wt):
            os.utime(p, (old, old))
        (wt / "nested" / "gone.txt").unlink()
        report, _ = self.run_sweep(apply=True, days=10)
        self.assertIn("active in the last 10 days", self.line(report, f"{wt}\t"))
        self.assertTrue(wt.exists())

    def test_symlinked_cwd_and_prefix_collision_protection(self) -> None:
        real_dir = self.tmp / "real-wts"
        real_dir.mkdir()
        link_dir = self.tmp / "link-wts"
        link_dir.mkdir()
        wt_foo = link_dir / "foo"
        wt_foobar = link_dir / "foo-bar"
        sh(self.repo, "git", "worktree", "add", "-q", "-b", "foo", str(wt_foo), "main")
        sh(self.repo, "git", "worktree", "add", "-q", "-b", "foo-bar", str(wt_foobar), "main")
        self.age(wt_foo, days=15)
        self.age(wt_foobar, days=15)
        # Move into real_dir and replace link_dir with a symlink so git records link-wts/* while lsof sees real-wts/*.
        shutil.move(str(wt_foo), str(real_dir / "foo"))
        shutil.move(str(wt_foobar), str(real_dir / "foo-bar"))
        link_dir.rmdir()
        link_dir.symlink_to(real_dir)

        orig_cwds = sweep_mod.process_cwds
        sweep_mod.process_cwds = lambda: frozenset({str((real_dir / "foo").resolve())})
        self.addCleanup(setattr, sweep_mod, "process_cwds", orig_cwds)
        buf = io.StringIO()
        sweep_mod.sweep([self.tmp / "projects", real_dir], True, 10, False, out=buf)
        self.assertIn("a process may be working in it", self.line(buf.getvalue(), f"{wt_foo}\t"))
        self.assertTrue((real_dir / "foo").exists())
        self.assertFalse((real_dir / "foo-bar").exists())

        # Case 2: current process cwd is foo-bar2; must NOT falsely protect sibling prefix foo2.
        wt_p1 = self.worktree("prefix")
        wt_p2 = self.worktree("prefix-sibling")
        self.age(wt_p1, days=15)
        self.age(wt_p2, days=15)
        sweep_mod.process_cwds = lambda: frozenset({str(wt_p2.resolve())})
        prev_cwd = os.getcwd()
        os.chdir(wt_p2)
        self.addCleanup(os.chdir, prev_cwd)
        report, _ = self.run_sweep(apply=True, days=10)
        self.assertIn("\tremove\t", self.line(report, f"{wt_p1}\t"))
        self.assertIn("a process may be working in it", self.line(report, f"{wt_p2}\t"))
        self.assertFalse(wt_p1.exists())
        self.assertTrue(wt_p2.exists())

    def test_predelete_recheck_catches_new_process_on_worktree_and_node_modules(self) -> None:
        wt_rm = self.worktree("race-proc-rm")
        self.commit("old-rm", wt_rm)
        self.age(wt_rm, days=15)
        wt_nm = self.worktree("race-proc-nm")
        (wt_nm / ".gitignore").write_text("*.env\nnode_modules/\n")
        sh(wt_nm, "git", "add", ".gitignore")
        sh(wt_nm, "git", "commit", "-q", "-m", "ignore")
        self.age(wt_nm, days=15)
        (wt_nm / "local.env").write_text("SECRET=1")
        (wt_nm / "node_modules" / "pkg").mkdir(parents=True)

        active_cwds: set[str] = {str(self.tmp)}
        orig_cwds, orig_size = sweep_mod.process_cwds, sweep_mod.size_kb
        sweep_mod.process_cwds = lambda: frozenset(active_cwds)
        self.addCleanup(setattr, sweep_mod, "process_cwds", orig_cwds)

        def spawn_proc_during_size(p: Path) -> int:
            res = orig_size(p)
            if p == wt_rm:
                active_cwds.add(str(wt_rm.resolve()))
            elif p == wt_nm / "node_modules":
                active_cwds.add(str(wt_nm.resolve()))
            return res

        sweep_mod.size_kb = spawn_proc_during_size
        self.addCleanup(setattr, sweep_mod, "size_kb", orig_size)
        report, _ = self.run_sweep(apply=True, days=10)
        self.assertIn("a process may be working in it", self.line(report, f"{wt_rm}\t"))
        self.assertTrue(wt_rm.exists())
        self.assertTrue((wt_nm / "node_modules").exists())

    def test_t3_v1_transitive_lineage_malformed_visited_and_multihop_companions(self) -> None:
        v1_child = self.worktree("v1-child")
        hop_a = self.worktree("hop-a")
        hop_b = self.worktree("hop-b")
        hop_c = self.worktree("hop-c")
        for wt in (v1_child, hop_a, hop_b, hop_c):
            self.commit(f"work-{wt.name}", wt)
            self.age(wt, days=15)
        stale_iso = datetime.fromtimestamp(time.time() - 15 * 86400, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        recent_iso = datetime.fromtimestamp(time.time() - 1 * 86400, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        db = Path(os.environ["AGENT_SWEEP_T3_DB"])
        con = sqlite3.connect(str(db))
        con.execute("CREATE TABLE projection_threads (thread_id TEXT, parent_thread_id TEXT, worktree_path TEXT, updated_at TEXT, last_visited_at TEXT, deleted_at TEXT)")
        con.execute("CREATE TABLE orchestration_v2_projection_threads (thread_id TEXT, updated_at TEXT, deleted_at TEXT, payload_json TEXT)")
        con.execute("CREATE TABLE orchestration_v2_projection_runs (thread_id TEXT, status TEXT)")
        con.execute("CREATE TABLE task_folders (root TEXT, real_root TEXT, project_path TEXT, repositories_json TEXT)")
        con.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('v2-root', 'running')")
        con.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('v2-mid', ?, NULL, ?)",
                    (stale_iso, json.dumps({"id": "v2-mid", "parentThreadId": "v2-root", "worktreePath": str(self.repo), "updatedAt": stale_iso})))
        con.execute("INSERT INTO projection_threads VALUES ('v1-leaf', 'v2-mid', ?, ?, NULL, NULL)", (str(v1_child), stale_iso))
        con.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('t-hop-c', ?, NULL, ?)",
                    (recent_iso, json.dumps({"id": "t-hop-c", "worktreePath": str(hop_c), "updatedAt": recent_iso})))
        # Multi-hop companion chain in reverse order: (A, B) before (B, C).
        con.execute("INSERT INTO task_folders VALUES (?, NULL, NULL, ?)", (str(hop_a), json.dumps([str(hop_b)])))
        con.execute("INSERT INTO task_folders VALUES (?, NULL, NULL, ?)", (str(hop_b), json.dumps([str(hop_c)])))
        con.commit()
        con.close()

        report, _ = self.run_sweep(apply=True, days=10)
        for wt in (v1_child, hop_a, hop_b, hop_c):
            self.assertIn("active in the last 10 days", self.line(report, f"{wt}\t"))
            self.assertTrue(wt.exists(), wt)

        # Malformed v1 last_visited_at must fail closed and keep the worktree.
        con = sqlite3.connect(str(db))
        con.execute("UPDATE projection_threads SET last_visited_at = 'not-a-date' WHERE thread_id = 'v1-leaf'")
        con.commit()
        con.close()
        report, _ = self.run_sweep(apply=True, days=10)
        self.assertIn("T3 thread activity could not be checked", self.line(report, "t3\twarning"))
        self.assertIn("T3 thread activity could not be checked", self.line(report, f"{v1_child}\t"))
        self.assertTrue(v1_child.exists())

    def test_untracked_dir_ignored_cache_does_not_reset_idle_and_tag_scan_timeout_fails_closed(self) -> None:
        wt = self.worktree("old-untracked-fresh-nm")
        self.age(wt, days=15)
        draft = wt / "draft"
        (draft / "node_modules" / "pkg").mkdir(parents=True)
        (draft / "note.txt").write_text("old note")
        (draft / "node_modules" / "pkg" / "index.js").write_text("fresh dep")
        old = time.time() - 15 * 86400
        os.utime(draft / "note.txt", (old, old))
        os.utime(draft, (old, old))
        report, _ = self.run_sweep(apply=True, days=10)
        self.assertIn("\tremove\t", self.line(report, f"{wt}\t"))
        self.assertFalse(wt.exists())

        # Moving an old file into a fresh untracked directory updates the dir mtime and keeps the worktree.
        moved_wt = self.worktree("old-file-moved-into-fresh-dir")
        self.age(moved_wt, days=15)
        fresh_dir = moved_wt / "reorg"
        fresh_dir.mkdir()
        (fresh_dir / "old-note.txt").write_text("moved today")
        os.utime(fresh_dir / "old-note.txt", (old, old))
        report, _ = self.run_sweep(apply=True, days=10)
        self.assertIn("active in the last 10 days", self.line(report, f"{moved_wt}\t"))
        self.assertTrue((fresh_dir / "old-note.txt").exists())

        # Local tag enumeration timeout must fail closed (tags_on_remote -> False).
        landed = self.landed_clone()
        real_run = sweep_mod.run

        def timeout_tags(args, *rest, **kw):
            if "refs/tags" in args:
                raise subprocess.TimeoutExpired(args, kw.get("timeout", 0))
            return real_run(args, *rest, **kw)

        sweep_mod.run = timeout_tags
        self.addCleanup(setattr, sweep_mod, "run", real_run)
        buf = io.StringIO()
        sweep_mod.sweep([self.wts], True, 10, False, out=buf, clone_roots=[self.wts])
        self.assertIn("\tkeep\t", self.line(buf.getvalue(), f"{landed}\t"))
        self.assertTrue(landed.exists())

    def test_untracked_glob_dirname_with_ignored_secret_is_kept(self) -> None:
        wt = self.worktree("glob-secret")
        self.age(wt, days=15)
        weird = wt / "[draft]*"
        weird.mkdir()
        (weird / "note.txt").write_text("hi")
        (weird / ".gitignore").write_text(".env.local\n")
        (weird / ".env.local").write_text("SECRET=1")
        old = time.time() - 15 * 86400
        for p in (weird / "note.txt", weird / ".gitignore", weird / ".env.local", weird):
            os.utime(p, (old, old))
        report, _ = self.run_sweep(apply=True, days=10)
        self.assertIn("could be secrets", self.line(report, f"{wt}\t"))
        self.assertTrue((weird / ".env.local").exists())

    def test_gh_pr_list_truncation_emits_warning(self) -> None:
        sh(self.repo, "git", "checkout", "-q", "-b", "squash-trunc")
        tip = self.commit("squash-trunc-work")
        sh(self.repo, "git", "push", "-q", "origin", "squash-trunc")
        sh(self.repo, "git", "checkout", "-q", "main")
        fake = self.tmp / "fake-gh-1000"
        fake.write_text(
            "#!/usr/bin/env python3\nimport json\n"
            f"items = [{{'headRefOid': {tip!r}, 'headRefName': 'squash-trunc', 'headRepository': {{'name': 'app'}}, 'headRepositoryOwner': {{'login': 'o'}}}}]\n"
            "items += [{'headRefOid': f'{i:040x}', 'headRefName': f'b{i}', 'headRepository': {'name': 'app'}, 'headRepositoryOwner': {'login': 'o'}} for i in range(999)]\n"
            "print(json.dumps(items))\n"
        )
        fake.chmod(0o755)
        os.environ["AGENT_SWEEP_GH"] = str(fake)
        report, _ = self.run_sweep(apply=False)
        self.assertIn("merged-PR lookup failed", self.line(report, "github\twarning"))
        self.assertIn("\tremove\t", self.line(report, "app:squash-trunc"))


class AgentSweepPropertyTest(unittest.TestCase):
    """Fast (<1s) pure-core property, fault-injection, and TOCTOU invariant tests."""

    def _base_snap(self, kind: str = "worktree", **overrides) -> object:
        now = 1_800_000_000.0
        defaults = dict(
            kind=kind, path="/wt/a", inside=True, locked=False, prunable_missing=False,
            hosted_worktrees=0, busy=False, status_ok=True, dirty=False, blocker="",
            raw_status="", branch="feat/x", sha="a" * 40, is_default_branch=False,
            finished=False, last_activity=now - 20 * 86400, t3_verified=True,
            t3_project=False, t3_held=False, t3_stamp=0.0, lost=(), stashes=0, tips=(),
        )
        defaults.update(overrides)
        return sweep_mod.CheckoutSnapshot(**defaults)

    def test_checkout_decision_safety_invariants_400_randomized_states(self) -> None:
        rng = random.Random(20261207)
        now = 1_800_000_000.0
        for _ in range(400):
            kind = rng.choice(("worktree", "clone"))
            days = rng.choice((0, 3, 10, 14))
            act = rng.choice((None, now - 30 * 86400, now - 5 * 86400, now - 10.0, now + 60.0))
            t3_stamp = rng.choice((0.0, now - 30 * 86400, now - 1 * 86400))
            snap = self._base_snap(
                kind=kind,
                inside=rng.choice((True, False)),
                locked=rng.choice((True, False)),
                prunable_missing=rng.choice((True, False)),
                hosted_worktrees=rng.choice((0, 1, 3)),
                busy=rng.choice((None, True, False)),
                status_ok=rng.choice((True, False)),
                dirty=rng.choice((True, False)),
                blocker=rng.choice(("", "ignored file .env (could be secrets)", "nested repository sub")),
                is_default_branch=rng.choice((True, False)),
                finished=rng.choice((True, False)),
                last_activity=act,
                t3_verified=rng.choice((True, False)),
                t3_project=rng.choice((True, False)),
                t3_held=rng.choice((True, False)),
                t3_stamp=t3_stamp,
            )
            dec = sweep_mod.decide_checkout(snap, days, now)
            if dec.action == "prune":
                self.assertEqual(kind, "worktree")
                self.assertTrue(snap.prunable_missing and snap.inside and not snap.locked)
            elif dec.action == "remove":
                self.assertIs(snap.busy, False)
                self.assertTrue(snap.status_ok and snap.last_activity is not None)
                self.assertTrue(snap.t3_verified and not snap.t3_held)
                self.assertEqual(snap.blocker, "")
                if kind == "worktree":
                    self.assertTrue(snap.inside and not snap.locked and not snap.is_default_branch)
                else:
                    self.assertEqual(snap.hosted_worktrees, 0)
                    self.assertFalse(snap.t3_project)
                expected_idle = max(snap.last_activity, snap.t3_stamp) < now - days * 86400
                self.assertTrue(expected_idle or snap.finished)
            else:
                self.assertEqual(dec.action, "keep")
                self.assertTrue(bool(dec.reason))

    def test_toctou_recheck_rejects_every_single_field_mutation(self) -> None:
        now = 1_800_000_000.0
        for kind in ("worktree", "clone"):
            first = self._base_snap(kind=kind, dirty=True, raw_status=" M a.txt", tips=(("feat/x", "a" * 40),))
            first_dec = sweep_mod.decide_checkout(first, 10, now)
            self.assertEqual(first_dec.action, "remove")
            # Identical snapshot succeeds.
            _, err = sweep_mod.recheck_checkout(first, first_dec, first, 10, now + 5)
            self.assertIsNone(err)
            # Disappearing worktree fails closed.
            dec_none, err_none = sweep_mod.recheck_checkout(first, first_dec, None, 10, now + 5)
            self.assertEqual(dec_none.action, "keep")
            self.assertIsNotNone(err_none)
            # Every adversarial mutation must abort removal.
            mutations = [
                {"sha": ""},
                {"sha": "b" * 40},
                {"branch": "other"},
                {"dirty": False},
                {"blocker": "ignored file .env (could be secrets)"},
                {"raw_status": " D a.txt"},
                {"stashes": 1},
                {"tips": (("feat/x", "b" * 40),)},
                {"busy": True},
                {"busy": None},
                {"status_ok": False},
                {"last_activity": None},
                {"last_activity": now - 60},
                {"t3_verified": False},
                {"t3_held": True},
                {"t3_stamp": now - 60},
            ] + ([{"locked": True}, {"inside": False}, {"is_default_branch": True}] if kind == "worktree"
                 else [{"hosted_worktrees": 1}, {"t3_project": True}])
            base_kw = dict(kind=kind, dirty=True, raw_status=" M a.txt", tips=(("feat/x", "a" * 40),))
            for mut in mutations:
                second = self._base_snap(**{**base_kw, **mut})
                dec2, err2 = sweep_mod.recheck_checkout(first, first_dec, second, 10, now + 5)
                self.assertEqual(dec2.action, "keep", f"{kind} mutation {mut} not rejected")
                self.assertIsNotNone(err2, f"{kind} mutation {mut} returned no error")

    def test_decide_node_modules_and_scratch_200_randomized_states(self) -> None:
        rng = random.Random(99)
        now = 1_800_000_000.0
        cutoff = now - 3 * 86400
        for _ in range(100):
            snap = self._base_snap(
                inside=rng.choice((True, False)), locked=rng.choice((True, False)),
                busy=rng.choice((None, True, False)), status_ok=rng.choice((True, False)),
                blocker=rng.choice(("", "ignored file .env (could be secrets)")),
                last_activity=rng.choice((None, now - 20 * 86400, now - 100)),
                t3_verified=rng.choice((True, False)), t3_held=rng.choice((True, False)),
            )
            dec = sweep_mod.decide_checkout(snap, 10, now)
            has_nm = rng.choice((True, False))
            if sweep_mod.decide_node_modules(snap, dec, has_nm):
                self.assertTrue(has_nm and dec.action == "keep" and dec.idle and snap.inside and not snap.locked)
                self.assertIs(snap.busy, False)
                self.assertTrue(snap.status_ok and snap.t3_verified and not snap.t3_held)

        sroots = frozenset({"/scratch"})
        for _ in range(150):
            entry = rng.choice(("/scratch/tool/job", "/scratch/tool/job-2", "/scratch/tool"))
            ev = frozenset({entry})
            cwds = rng.choice((None, frozenset(), frozenset({"/scratch/tool/job/sub"}), frozenset({"/scratch/tool/job-2"})))
            t3_checked = rng.choice((True, False))
            t3 = rng.choice((
                None,
                sweep_mod.T3State({}, {}, frozenset({"/scratch"})),
                sweep_mod.T3State({"/scratch/tool/job": now - 100}, {}, frozenset()),
                sweep_mod.T3State({}, {"/scratch/tool/job": now + 100}, frozenset()),
                sweep_mod.T3State({}, {}, frozenset({"/scratch/tool/job"})),
                sweep_mod.T3State({"/scratch/tool/job": now - 20 * 86400}, {}, frozenset()),
            ))
            mtime = rng.choice((now - 10 * 86400, now - 100))
            verdict = sweep_mod.decide_scratch(ev, sroots, cwds, t3, t3_checked, mtime, cutoff, now)
            if verdict == "remove":
                self.assertIsNotNone(cwds)
                self.assertFalse(t3_checked and t3 is None)
                self.assertLess(mtime, cutoff)
                self.assertFalse(sweep_mod.paths_under(cwds, ev))
                if t3 is not None:
                    self.assertFalse(any(sweep_mod.paths_under(ev, (p,)) for p in t3.projects if not sweep_mod.paths_under(sroots, (p,))))
                    self.assertFalse(any(u > now and sweep_mod.paths_under(ev, (hp,)) for hp, u in t3.holds.items()))
                    self.assertFalse(any(s >= cutoff and sweep_mod.paths_under(ev, (sp,)) for sp, s in t3.stamps.items()))

    def test_t3_state_fault_injections_and_deep_graphs(self) -> None:
        now = 1_800_000_000.0
        old_iso = "2020-01-01T00:00:00Z"
        pure_norm = lambda p: frozenset({os.path.normpath(p)})
        base = {
            "has_threads_table": True, "has_v1_visited": True,
            "runs": [], "runtime_requests": [], "subagents": [], "task_folders": [],
            "v1_threads": [], "v2_threads": [], "workflows": [], "projects": [],
        }
        # Every corrupt / partial DB shape must fail closed (None).
        corrupt_cases = [
            {**base, "has_threads_table": False},
            {**base, "v2_threads": [("t1", old_iso, "{bad-json")]},
            {**base, "v2_threads": [("t1", old_iso, "[]")]},
            {**base, "v2_threads": [("t1", old_iso, json.dumps({"worktreePath": 123, "updatedAt": old_iso}))]},
            {**base, "v2_threads": [("t1", old_iso, json.dumps({"worktreePath": "/wt", "updatedAt": old_iso, "taskFolders": "bad"}))]},
            {**base, "v2_threads": [("t1", old_iso, json.dumps({"worktreePath": "/wt", "updatedAt": old_iso, "snoozedUntil": "bogus"}))]},
            {**base, "v2_threads": [("t1", old_iso, json.dumps({"worktreePath": "/wt", "updatedAt": old_iso, "lastVisitedAt": "bogus"}))]},
            {**base, "v1_threads": [("/wt", old_iso, None, None, None, "bogus", "t1", None)]},
            {**base, "v1_threads": [("/wt", "bogus", None, None, None, None, "t1", None)]},
            {**base, "workflows": [(None, "running", None)]},
            {**base, "workflows": [(None, "running", "{bad")]},
            {**base, "workflows": [(None, "running", "[]")]},
            {**base, "workflows": [(None, "running", json.dumps({"worktreePath": 123}))]},
            {**base, "v2_threads": [("t1", old_iso, json.dumps({"worktreePath": "/wt", "updatedAt": old_iso, "parentThreadId": 123}))]},
            {**base, "v2_threads": [("t1", old_iso, json.dumps({"worktreePath": "/wt", "updatedAt": old_iso, "lineage": "bad"}))]},
            {**base, "v2_threads": [("t1", old_iso, json.dumps({"worktreePath": "/wt", "updatedAt": old_iso, "lineage": {"parentThreadId": 123}}))]},
            {**base, "v1_threads": [("/wt", old_iso, None, None, None, None, "t1", 123)]},
            {**base, "task_folders": [("/a", None, None, "{bad")]},
            {**base, "task_folders": [("/a", None, None, "{}")]},
        ]
        for case in corrupt_cases:
            self.assertIsNone(sweep_mod.build_t3_state(case, now, norm=pure_norm), case)

        # Deep 1,500-node companion chain must propagate iteratively without RecursionError.
        n = 1500
        tfs = [(f"/wt/{i}", None, None, json.dumps([f"/wt/{i + 1}"])) for i in range(n)]
        tfs.reverse()
        deep = {
            **base,
            "runs": [("t-last", "running")],
            "v2_threads": [("t-last", old_iso, json.dumps({"id": "t-last", "worktreePath": f"/wt/{n}", "updatedAt": old_iso}))],
            "task_folders": tfs,
        }
        st = sweep_mod.build_t3_state(deep, now, norm=pure_norm)
        self.assertIsNotNone(st)
        self.assertTrue(st.held_for(frozenset({"/wt/0"}), now))

    def test_path_boundary_and_github_slug_properties(self) -> None:
        self.assertFalse(sweep_mod.is_same_or_under("/a/foo-bar", "/a/foo"))
        self.assertTrue(sweep_mod.is_same_or_under("/a/foo/bar", "/a/foo"))
        self.assertTrue(sweep_mod.is_same_or_under("/a/foo", "/a/foo/"))
        self.assertTrue(sweep_mod.is_same_or_under("/anything", "/"))
        for url, want in (
            ("https://github.com/org/repo.git", "org/repo"),
            ("https://github.com/org/repo/", "org/repo"),
            ("git@github.com:org/repo.git", "org/repo"),
            ("ssh://git@github.com/org/repo.git", "org/repo"),
            ("https://evil-github.com/org/repo.git", None),
            ("https://gitlab.com/org/repo.git", None),
        ):
            m = sweep_mod.GITHUB_SLUG.search(url)
            self.assertEqual(m.group(1) if m else None, want, url)


if __name__ == "__main__":
    unittest.main()
