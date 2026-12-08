#!/usr/bin/env python3
"""Offline tests for scripts/t3-workflows and workflows/t3/*.ts."""

from __future__ import annotations

import base64
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "t3-workflows"
TEST_SCRIPT = Path(__file__).resolve()
WORKFLOWS_DIR = REPO_ROOT / "workflows" / "t3"
DOCS_FILE = REPO_ROOT / "docs" / "t3-workflows.md"
READY_FOR_AGENT_TESTS = REPO_ROOT / "scripts" / "test-ready-for-agent-worker.mjs"
WAVE1_WORKFLOW_TESTS = REPO_ROOT / "scripts" / "test-wave1-workflows.mjs"


def make_git_repo(root: Path, files: dict[str, tuple[str, int]]) -> Path:
    root.mkdir(parents=True)
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgSign=false"]
    subprocess.run([*git, "init", "-q"], check=True)
    for rel, (text, mode) in files.items():
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        dest.chmod(mode)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "init"], check=True)
    return root


class T3WorkflowsInstallerTest(unittest.TestCase):
    def run_cli(
        self, *args: str, wf_dir: Path | str, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["T3CODE_WORKFLOWS"] = str(wf_dir)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["python3", str(SCRIPT), *args],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_install_status_and_uninstall_preserve_user_files_and_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wf_dir = Path(tmp) / "workflows"
            wf_dir.mkdir()
            user_wf = wf_dir / "custom-user.ts"
            user_wf.write_text("// user workflow\n", encoding="utf-8")
            user_alias = wf_dir / "my-custom-alias.ts"
            user_alias.symlink_to(WORKFLOWS_DIR / "silo-contract-sync.ts")

            st0 = self.run_cli("status", wf_dir=wf_dir)
            self.assertEqual(st0.returncode, 1)
            self.assertIn("missing", st0.stdout)
            self.assertIn("custom-user.ts", st0.stdout)

            dry = self.run_cli("install", "--dry-run", wf_dir=wf_dir)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertFalse((wf_dir / "dockhand-git-deploy.ts").exists())

            inst = self.run_cli("install", wf_dir=wf_dir)
            self.assertEqual(inst.returncode, 0, inst.stderr)
            self.assertTrue((wf_dir / ".config").is_dir())
            for name in ("dockhand-git-deploy.ts", "silo-contract-sync.ts"):
                link = wf_dir / name
                self.assertTrue(link.is_symlink())
                self.assertEqual(link.resolve(), (WORKFLOWS_DIR / name).resolve())

            st1 = self.run_cli("status", wf_dir=wf_dir)
            self.assertEqual(st1.returncode, 0, st1.stdout + st1.stderr)
            self.assertIn("config=unconfigured", st1.stdout)

            cfg_file = wf_dir / ".config" / "silo-contract-sync.json"
            cfg_file.write_text('{"siloServerRepo":"~/server"}\n', encoding="utf-8")
            st2 = self.run_cli("status", wf_dir=wf_dir)
            self.assertEqual(st2.returncode, 0)
            self.assertIn("config=configured", st2.stdout)

            # Uninstall removes only exact DevKit-named symlinks; user files, aliases, and .config stay
            un = self.run_cli("uninstall", wf_dir=wf_dir)
            self.assertEqual(un.returncode, 0, un.stderr)
            self.assertFalse((wf_dir / "dockhand-git-deploy.ts").exists())
            self.assertFalse((wf_dir / "silo-contract-sync.ts").exists())
            self.assertTrue(user_wf.exists())
            self.assertTrue(user_alias.is_symlink())
            self.assertTrue(cfg_file.exists())

    def test_force_preserves_existing_backups_and_handles_directory_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wf_dir = Path(tmp) / "workflows"
            wf_dir.mkdir()
            existing = wf_dir / "silo-contract-sync.ts"
            existing.write_text("// first local version\n", encoding="utf-8")

            res = self.run_cli("install", wf_dir=wf_dir)
            self.assertEqual(res.returncode, 1)
            self.assertIn("conflict", res.stderr)
            self.assertFalse(existing.is_symlink())

            # First --force creates .bak-devkit
            forced1 = self.run_cli("install", "--force", wf_dir=wf_dir)
            self.assertEqual(forced1.returncode, 0, forced1.stderr)
            self.assertTrue(existing.is_symlink())
            backup1 = wf_dir / "silo-contract-sync.ts.bak-devkit"
            self.assertEqual(backup1.read_text(encoding="utf-8"), "// first local version\n")

            # Replace symlink with another local file and also place a directory at .bak-devkit.2
            existing.unlink()
            existing.write_text("// second local version\n", encoding="utf-8")
            collision_dir = wf_dir / "silo-contract-sync.ts.bak-devkit.2"
            collision_dir.mkdir()

            forced2 = self.run_cli("install", "--force", wf_dir=wf_dir)
            self.assertEqual(forced2.returncode, 0, forced2.stderr)
            self.assertTrue(existing.is_symlink())
            self.assertEqual(backup1.read_text(encoding="utf-8"), "// first local version\n")
            self.assertTrue(collision_dir.is_dir())
            backup3 = wf_dir / "silo-contract-sync.ts.bak-devkit.3"
            self.assertEqual(backup3.read_text(encoding="utf-8"), "// second local version\n")

    def test_install_does_not_chmod_through_config_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            external = Path(tmp) / "external-config"
            external.mkdir()
            os.chmod(external, 0o755)
            wf_dir = Path(tmp) / "workflows"
            wf_dir.mkdir()
            (wf_dir / ".config").symlink_to(external)

            inst = self.run_cli("install", wf_dir=wf_dir)
            self.assertEqual(inst.returncode, 0, inst.stderr)
            mode = stat.S_IMODE(os.stat(external).st_mode)
            self.assertEqual(mode, 0o755)


def ts_runner_cmd() -> list[str]:
    bun = shutil.which("bun")
    if bun:
        return [bun]
    node = shutil.which("node")
    if not node:
        raise AssertionError("bun or node must be installed to validate TS workflows")
    ver = subprocess.run([node, "-p", "process.versions.node"], capture_output=True, text=True, check=True).stdout.strip()
    parts = [int(p) for p in ver.split(".")[:2]]
    if parts[0] > 23 or (parts[0] == 23 and parts[1] >= 6) or (parts[0] == 22 and parts[1] >= 18):
        return [node]
    if (parts[0] == 23 and parts[1] < 6) or (parts[0] == 22 and parts[1] >= 6):
        return [node, "--experimental-strip-types"]
    raise AssertionError(f"Node {ver} does not support running TypeScript workflows; install bun or Node >= 22.6")


class T3WorkflowDefinitionsTest(unittest.TestCase):
    def test_no_private_host_data_in_public_files(self) -> None:
        files = [*sorted(WORKFLOWS_DIR.glob("*.ts")), DOCS_FILE, SCRIPT, TEST_SCRIPT, READY_FOR_AGENT_TESTS, WAVE1_WORKFLOW_TESTS]
        self.assertGreaterEqual(len(files), 9)

        forbidden_patterns = [
            (r"/" + "Users/[A-Za-z0-9._-]+", "hardcoded macOS user path"),
            (r"\b192\.168\.\d+\.\d+\b", "private RFC1918 192.168.x.x IP"),
            (r"\b10\.\d+\.\d+\.\d+\b", "private RFC1918 10.x.x.x IP"),
            (r"\b172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+\b", "private RFC1918 172.16-31.x.x IP"),
            # Split literals so this file does not match its own patterns.
            (r"\bgh" + r"[pousr]_[A-Za-z0-9]{36,}", "GitHub token"),
            (r"\bgithub" + r"_pat_[A-Za-z0-9_]{20,}", "GitHub fine-grained token"),
            (r"\bsk" + r"-(?:ant-)?[A-Za-z0-9_-]{20,}", "API secret key"),
            (r"\bAK" + r"IA[0-9A-Z]{16}\b", "AWS access key"),
            (r"-----BEGIN [A-Z ]*" + r"PRIVATE KEY-----", "private key"),
            (r"(?i)bearer\s+" + r"[A-Za-z0-9._~+/-]{24,}", "bearer token"),
        ]

        for f in files:
            text = f.read_text(encoding="utf-8")
            for pattern, label in forbidden_patterns:
                # Boolean only: a failure message must never echo the matched secret.
                self.assertFalse(
                    re.search(pattern, text) is not None,
                    f"{f.relative_to(REPO_ROOT)} contains forbidden {label}",
                )

    def test_workflows_register_and_handle_absent_config_and_tilde_env(self) -> None:
        runner_cmd = ts_runner_cmd()

        harness = r"""
import path from "node:path";
import { pathToFileURL } from "node:url";

const registered = [];
const makeSchema = (kind) => ({ _kind: kind });

globalThis.Schema = {
  String: makeSchema("String"),
  Number: makeSchema("Number"),
  Boolean: makeSchema("Boolean"),
  Void: makeSchema("Void"),
  Null: makeSchema("Null"),
  Struct: (fields) => ({ _kind: "Struct", fields }),
  Array: (item) => ({ _kind: "Array", item }),
  Literals: (vals) => ({ _kind: "Literals", vals }),
  NullOr: (inner) => ({ _kind: "NullOr", inner }),
  optional: (inner) => ({ _kind: "optional", inner }),
  Record: (k, v) => ({ _kind: "Record", k, v }),
  Union: (members) => {
    if (!Array.isArray(members)) {
      throw new TypeError("Schema.Union requires an array of schemas");
    }
    return { _kind: "Union", members };
  },
};

const makeEff = (tag, payload = {}) => {
  const eff = { _tag: tag, ...payload };
  eff[Symbol.iterator] = function* () {
    return yield eff;
  };
  return eff;
};

const runGen = async (genFn) => {
  const iter = genFn();
  let stepRes = iter.next();
  while (!stepRes.done) {
    const val = await resolveEff(stepRes.value);
    stepRes = iter.next(val);
  }
  return stepRes.value;
};

let stepDepth = 0;
const resolveEff = async (eff) => {
  if (!eff || typeof eff !== "object") return eff;
  if (eff._tag === "gen") return runGen(eff.f);
  if (eff._tag === "sync") return eff.f();
  if (eff._tag === "tryPromise") return eff.f();
  if (eff._tag === "skip") throw { _skipped: true, reason: eff.reason };
  if (eff._tag === "store") {
    if (stepDepth <= 0) {
      throw new Error(`T3.store.${eff.op} called outside a step()`);
    }
    return eff.f();
  }
  if (eff._tag === "step") {
    stepDepth += 1;
    try {
      return await resolveEff(eff.eff);
    } finally {
      stepDepth -= 1;
    }
  }
  if (eff._tag === "noop") return undefined;
  return eff;
};

globalThis.Effect = {
  fn: (f) => (payload, run) => runGen(() => f(payload, run)),
  gen: (f) => makeEff("gen", { f }),
  sync: (f) => makeEff("sync", { f }),
  tryPromise: (f) => makeEff("tryPromise", { f }),
  all: (xs, opts) => makeEff("all", { xs, opts }),
};

globalThis.Option = {
  isNone: (x) => x == null || x._tag === "None",
  getOrUndefined: (x) => (x && x._tag === "Some" ? x.value : undefined),
};

globalThis.Duration = {};
globalThis.Schedule = {
  exponential: (d) => ({ _tag: "exponential", d }),
};

const stepFn = Object.assign((name, opts, eff) => makeEff("step", { name, opts, eff }), {
  try: (name, opts, eff) => makeEff("step", { name, opts, eff, try: true }),
});
const agentFn = Object.assign((name, opts) => makeEff("agent", { name, opts }), {
  try: (name, opts) => makeEff("agent", { name, opts, try: true }),
});

globalThis.T3 = {
  workflow: (name, options, body) => {
    registered.push({
      name,
      version: options.version,
      triggerCount: Array.isArray(options.triggers) ? options.triggers.length : 0,
      body,
    });
    return { name, version: options.version };
  },
  step: stepFn,
  agent: agentFn,
  ask: () => makeEff("noop"),
  wait: () => makeEff("noop"),
  sleep: () => makeEff("noop"),
  title: () => makeEff("noop"),
  tags: () => makeEff("noop"),
  subject: () => makeEff("noop"),
  stop: (reason) => makeEff("stop", { reason }),
  skip: (reason) => makeEff("skip", { reason }),
  invoke: () => makeEff("noop"),
  start: () => makeEff("noop"),
  runs: () => makeEff("sync", { f: () => [] }),
  cancel: () => makeEff("noop"),
  within: (_pool, _opts, eff) => eff,
  store: {
    entry: (key, schema) => ({
      key,
      schema,
      get: makeEff("store", { op: "get", f: () => ({ _tag: "None" }) }),
      set: () => makeEff("store", { op: "set", f: () => undefined }),
      delete: makeEff("store", { op: "delete", f: () => undefined }),
    }),
    entries: () => makeEff("store", { op: "entries", f: () => [] }),
    transaction: (eff) => makeEff("store", { op: "transaction", f: () => resolveEff(eff) }),
  },
  every: (interval) => ({ _trigger: "every", interval }),
  daily: (time, opts) => ({ _trigger: "daily", time, opts }),
  webhook: (name, opts) => ({ _trigger: "webhook", name, opts }),
  Tick: makeSchema("Tick"),
  WebhookRequest: makeSchema("WebhookRequest"),
  Issue: makeSchema("Issue"),
  IssueDetail: makeSchema("IssueDetail"),
  PullRequest: makeSchema("PullRequest"),
  PullRequestStanding: makeSchema("PullRequestStanding"),
};

const modules = {};
for (const file of process.argv.slice(2)) {
  modules[path.basename(file, ".ts")] = await import(pathToFileURL(path.resolve(file)).href);
}

const helpers = {};
const treeOf = (repoPath) => {
  try {
    return { tree: Object.fromEntries(modules["dockhand-git-deploy"].listExpectedTree({ repoPath }, "HEAD")) };
  } catch (err) {
    return { error: String(err && err.message ? err.message : err) };
  }
};
helpers.plainTree = treeOf(process.env.PLAIN_TREE_REPO);
helpers.execTree = treeOf(process.env.EXEC_TREE_REPO);
helpers.deletePy = modules["dockhand-git-deploy"].buildDeletePy(process.env.DELETE_ROOT, ".deployed-sha");
helpers.bashArray = modules["silo-contract-sync"].parseBashArray(
  'X=1\nSELECTED=(\n  # comment\n  one "two" \'three\'\n  four # trailing\n)\n',
  "SELECTED"
);

const byName = new Map();
for (const entry of registered) {
  const prev = byName.get(entry.name);
  if (!prev || entry.version > prev.version) {
    byName.set(entry.name, entry);
  }
}
const results = {};

for (const pollName of ["dockhand-git-deploy-poll", "silo-contract-sync-daily", "ready-for-agent-scanner", "morning-pr-ci-sweep-daily", "fleet-drift-issue-sweep-daily"]) {
  try {
    await byName.get(pollName).body({ scheduledAt: "2026-11-29T09:00:00Z" }, { id: "run-1" });
    results[pollName] = { skipped: false };
  } catch (err) {
    if (err && err._skipped) {
      results[pollName] = { skipped: true, reason: err.reason };
    } else {
      throw err;
    }
  }
}

for (const manualName of ["dockhand-git-deploy", "silo-contract-sync", "ready-for-agent-worker", "morning-pr-ci-sweep", "fleet-drift-issue-sweep"]) {
  try {
    await byName.get(manualName).body({}, { id: "run-2" });
    results[manualName] = { threw: false };
  } catch (err) {
    results[manualName] = { threw: true, message: String(err && err.message ? err.message : err) };
  }
}

console.log(
  JSON.stringify({
    registered: registered.map((r) => ({
      name: r.name,
      version: r.version,
      triggerCount: r.triggerCount,
      hasBody: typeof r.body === "function",
    })),
    results,
    helpers,
  })
);
"""

        wf_files = sorted(str(p) for p in WORKFLOWS_DIR.glob("*.ts"))
        with tempfile.TemporaryDirectory() as tmp:
            harness_path = Path(tmp) / "load_check.mjs"
            harness_path.write_text(harness, encoding="utf-8")
            fake_home = Path(tmp) / "home"
            fake_home.mkdir()
            env = os.environ.copy()
            env["HOME"] = str(fake_home)
            env["T3CODE_WORKFLOWS"] = "~/custom-t3-workflows"
            plain_repo = make_git_repo(Path(tmp) / "plain", {"café.py": ("x\n", 0o644), "pkg/a b.py": ("y\n", 0o644)})
            exec_repo = make_git_repo(Path(tmp) / "exec", {"run.sh": ("#!/bin/sh\n", 0o755)})
            env["PLAIN_TREE_REPO"] = str(plain_repo)
            env["EXEC_TREE_REPO"] = str(exec_repo)
            delete_root = Path(tmp) / "delete-root"
            env["DELETE_ROOT"] = str(delete_root)

            res = subprocess.run(
                [*runner_cmd, str(harness_path), *wf_files],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")
            payload = json.loads(res.stdout.strip())
            loaded = payload["registered"]
            names = {(entry["name"], entry["version"]) for entry in loaded}
            self.assertEqual(len(names), len(loaded), "duplicate (name, version) registered")
            self.assertIn(("dockhand-git-deploy", 1), names)
            self.assertIn(("dockhand-git-deploy-poll", 1), names)
            self.assertIn(("silo-contract-sync", 4), names)
            self.assertIn(("silo-contract-sync", 5), names)
            self.assertIn(("silo-contract-sync-daily", 4), names)
            self.assertIn(("ready-for-agent-worker", 2), names)
            self.assertIn(("ready-for-agent-scanner", 2), names)
            self.assertIn(("morning-pr-ci-sweep", 1), names)
            self.assertIn(("morning-pr-ci-sweep-daily", 1), names)
            self.assertIn(("fleet-drift-issue-sweep", 1), names)
            self.assertIn(("fleet-drift-issue-sweep-daily", 1), names)

            # Both polls skip cleanly when config is missing, and tilde in T3CODE_WORKFLOWS expanded
            expected_expanded = str(fake_home / "custom-t3-workflows" / ".config")
            for poll_name in ("dockhand-git-deploy-poll", "silo-contract-sync-daily", "ready-for-agent-scanner", "morning-pr-ci-sweep-daily", "fleet-drift-issue-sweep-daily"):
                self.assertTrue(payload["results"][poll_name]["skipped"], poll_name)
                self.assertIn(expected_expanded, payload["results"][poll_name]["reason"])

            helpers = payload["helpers"]
            # Unquoted NUL-delimited paths: non-ASCII and spaces stay literal.
            self.assertEqual(sorted(helpers["plainTree"]["tree"]), ["café.py", "pkg/a b.py"])
            # Executable modes cannot be reproduced by the writers, so they are rejected up front.
            self.assertIn("Unsupported Git entry run.sh (mode 100755", helpers["execTree"]["error"])
            self.assertEqual(helpers["bashArray"], ["one", "two", "three", "four"])

            # Delete script: an emptied directory goes even with a leftover cache; a live directory keeps its cache.
            for rel in ("foo/__init__.py", "foo/__pycache__/x.pyc", "bar/a.py", "bar/b.py", "bar/__pycache__/a.pyc"):
                (delete_root / rel).parent.mkdir(parents=True, exist_ok=True)
                (delete_root / rel).write_text("", encoding="utf-8")
            paths_arg = base64.b64encode(gzip.compress(json.dumps({"paths": ["foo/__init__.py", "bar/b.py"]}).encode())).decode()
            deleted = subprocess.run(["python3", "-c", helpers["deletePy"], paths_arg], capture_output=True, text=True, check=False)
            self.assertEqual(deleted.returncode, 0, deleted.stderr)
            self.assertFalse((delete_root / "foo").exists())
            self.assertTrue((delete_root / "bar" / "__pycache__" / "a.pyc").exists())
            self.assertFalse((delete_root / "bar" / "b.py").exists())

            for manual_name in ("dockhand-git-deploy", "silo-contract-sync", "ready-for-agent-worker", "morning-pr-ci-sweep", "fleet-drift-issue-sweep"):
                self.assertTrue(payload["results"][manual_name]["threw"], manual_name)
                self.assertIn(expected_expanded, payload["results"][manual_name]["message"])

    def test_ready_for_agent_worker_unit_tests(self) -> None:
        runner_cmd = ts_runner_cmd()
        res = subprocess.run([*runner_cmd, str(READY_FOR_AGENT_TESTS)], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")
        self.assertNotIn("not ok", res.stdout + res.stderr)

    def test_wave1_workflow_unit_tests(self) -> None:
        runner_cmd = ts_runner_cmd()
        res = subprocess.run([*runner_cmd, str(WAVE1_WORKFLOW_TESTS)], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")
        self.assertNotIn("not ok", res.stdout + res.stderr)

    def test_idle_probe_python_handles_null_api_probe(self) -> None:
        # Verify the exact json.loads(...) pattern used in dockhand-git-deploy.ts executes cleanly with null.
        src = (WORKFLOWS_DIR / "dockhand-git-deploy.ts").read_text(encoding="utf-8")
        self.assertIn("probe = json.loads(", src)
        self.assertNotIn("`probe = ${JSON.stringify(cfg.apiProbe)}`", src)

        py_snippet = "\n".join([
            "import json",
            f"probe = json.loads({json.dumps(json.dumps(None))})",
            "active = []",
            "if probe and (probe.get('jobsUrl') or probe.get('dashboardStatusUrl')):",
            "    active.append('unexpected')",
            "print(json.dumps({'idle': len(active) == 0, 'activeItems': active}))",
        ])
        res = subprocess.run(["python3", "-c", py_snippet], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), {"idle": True, "activeItems": []})


if __name__ == "__main__":
    unittest.main()
