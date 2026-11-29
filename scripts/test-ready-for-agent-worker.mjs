// Offline unit tests for workflows/t3/ready-for-agent-worker.ts.
// Plain assert script so CI can run it under bun or node: scripts/test-t3-workflows.py drives it.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

let failures = 0;
const test = (name, fn) => {
  try {
    fn();
    console.log(`ok - ${name}`);
  } catch (err) {
    failures++;
    console.error(`not ok - ${name}\n${err && err.stack ? err.stack : err}`);
  }
};

const noop = () => ({});
const fakeSchema = {
  String: {},
  Number: {},
  Boolean: {},
  Void: {},
  Null: {},
  Literals: () => ({}),
  Struct: () => ({}),
  Array: () => ({}),
  NullOr: () => ({}),
  optional: () => ({}),
  Record: () => ({}),
};
globalThis.Schema = fakeSchema;
globalThis.Effect = {
  fn: (fn) => fn,
  gen: (fn) => fn,
  sync: (fn) => fn,
  try: (fn) => fn,
  fail: (err) => err,
};
globalThis.Option = {
  isSome: () => false,
  isNone: () => true,
  getOrElse: (_o, fallback) => fallback(),
};
globalThis.Duration = {};
globalThis.Schedule = { exponential: () => ({}) };
globalThis.T3 = {
  workflow: (name, opts, body) => ({ name, opts, body }),
  step: Object.assign(noop, { try: noop }),
  agent: Object.assign(noop, { try: noop }),
  ask: noop,
  sleep: noop,
  title: noop,
  tags: noop,
  subject: noop,
  stop: noop,
  skip: noop,
  start: noop,
  runs: noop,
  within: noop,
  store: { entry: () => ({ get: noop, set: noop, update: noop, delete: noop }), transaction: noop },
  every: (d) => ({ every: d }),
  pullRequests: { wait: noop },
  Tick: {},
};

const mod = await import(new URL("../workflows/t3/ready-for-agent-worker.ts", import.meta.url).href);

test("melbourneDateKey uses Australia/Melbourne local calendar date (not UTC)", () => {
  assert.equal(mod.melbourneDateKey(new Date("2026-11-29T13:30:00Z")), "2026-11-30");
  assert.equal(mod.melbourneDateKey(new Date("2026-11-29T01:00:00Z")), "2026-11-29");
});

test("sortIssuesByPriority orders critical -> high -> medium -> low -> unranked -> oldest", () => {
  const sorted = mod.sortIssuesByPriority([
    { number: 5, createdAt: "2026-11-01T00:00:00Z", labels: ["low"] },
    { number: 4, createdAt: "2026-11-02T00:00:00Z", labels: ["bug"] },
    { number: 3, createdAt: "2026-11-05T00:00:00Z", labels: ["critical", "bug"] },
    { number: 2, createdAt: "2026-11-03T00:00:00Z", labels: ["high"] },
    { number: 1, createdAt: "2026-11-01T00:00:00Z", labels: ["high"] },
    { number: 6, createdAt: "2026-11-01T00:00:00Z", labels: ["medium"] },
  ]);
  assert.deepEqual(
    sorted.map((x) => x.number),
    [3, 1, 2, 6, 5, 4]
  );
});

test("evaluateTrustGate trusts owner as author or labeller, blocks external + bot", () => {
  const owner = "Example-Owner";
  assert.equal(mod.evaluateTrustGate("Example-Owner", "github-actions[bot]", owner).trusted, true);
  assert.equal(mod.evaluateTrustGate("random-user", "example-owner", owner).trusted, true);
  assert.equal(mod.evaluateTrustGate("random-user", "github-actions[bot]", owner).trusted, false);
  assert.equal(mod.evaluateTrustGate(null, null, owner).trusted, false);
});

test("evaluateRiskBrake excludes lockfiles, catches docs/CODEOWNERS + renames, and fingerprints labels/body edits", () => {
  const safe = mod.evaluateRiskBrake({
    title: "fix(services): align timer icon key",
    body: "Fixes #25",
    labels: ["bug"],
    files: [
      { path: "custom_components/airtouch/icons.json", previousPath: null, additions: 1, deletions: 1 },
      { path: "pdm.lock", previousPath: null, additions: 900, deletions: 400 },
    ],
  });
  assert.equal(safe.tripped, false);
  assert.equal(safe.countedFiles, 1);
  assert.equal(safe.countedLines, 2);

  const labelAdded = mod.evaluateRiskBrake({
    title: "fix(services): align timer icon key",
    body: "Fixes #25",
    labels: ["bug", "breaking"],
    files: [
      { path: "custom_components/airtouch/icons.json", previousPath: null, additions: 1, deletions: 1 },
    ],
  });
  assert.equal(labelAdded.tripped, true);
  assert.notEqual(labelAdded.riskFingerprint, safe.riskFingerprint);

  // A label or body edit alone, with the same files, must invalidate an earlier risk approval.
  const base = {
    title: "fix(services): align timer icon key",
    body: "Fixes #25",
    labels: ["bug"],
    files: [{ path: "custom_components/airtouch/icons.json", previousPath: null, additions: 1, deletions: 1 }],
  };
  const baseFingerprint = mod.evaluateRiskBrake(base).riskFingerprint;
  assert.notEqual(mod.evaluateRiskBrake({ ...base, labels: ["bug", "docs"] }).riskFingerprint, baseFingerprint);
  assert.notEqual(mod.evaluateRiskBrake({ ...base, body: "Fixes #25\n\nAlso touches deploy." }).riskFingerprint, baseFingerprint);
  assert.equal(mod.evaluateRiskBrake({ ...base }).riskFingerprint, baseFingerprint);

  const docsCodeowners = mod.evaluateRiskBrake({
    title: "chore: update owners",
    body: "",
    labels: [],
    files: [{ path: "docs/CODEOWNERS", previousPath: null, additions: 1, deletions: 0 }],
  });
  assert.equal(docsCodeowners.tripped, true);

  const renamedSensitive = mod.evaluateRiskBrake({
    title: "chore: move workflow",
    body: "",
    labels: [],
    files: [
      {
        path: "scripts/old-ci.yml",
        previousPath: ".github/workflows/ci.yml",
        additions: 0,
        deletions: 0,
      },
    ],
  });
  assert.equal(renamedSensitive.tripped, true);
});

test("isActionsQuotaError requires github-actions app, jobNeverStarted, and explicit job-not-started diagnostic", () => {
  assert.equal(
    mod.isActionsQuotaError(
      "The job was not started because recent account payments have failed or your spending limit needs to be increased.",
      "github-actions",
      true
    ),
    true
  );
  assert.equal(
    mod.isActionsQuotaError(
      "The job was not started because recent account payments have failed or your spending limit needs to be increased.",
      "github-actions",
      false
    ),
    false
  );
  assert.equal(
    mod.isActionsQuotaError(
      "The job was not started because recent account payments have failed or your spending limit needs to be increased.",
      "third-party-ci",
      true
    ),
    false
  );
  assert.equal(
    mod.isActionsQuotaError(
      "Test failed: your spending limit needs to be increased",
      "github-actions",
      true
    ),
    false
  );
});

test("detectHumanIntervention catches edited human comments and unrecorded replies in bot threads", () => {
  const onlyBotsAndRecordedSelf = mod.detectHumanIntervention({
    reviews: [{ id: "rev-bot", authorLogin: "sourcery-ai", state: "COMMENTED", body: "nit" }],
    issueComments: [
      { id: "c-bot", authorLogin: "plaintext-review", body: "summary" },
      { id: "c-wf", authorLogin: "Artic0din", body: "Local validation evidence" },
    ],
    reviewThreads: [
      {
        id: "t-bot",
        rootAuthorLogin: "sourcery-ai",
        rootCommentId: "rc-1",
        comments: [
          { id: "rc-1", authorLogin: "sourcery-ai", body: "nit" },
          { id: "rc-wf-reply", authorLogin: "Artic0din", body: "Fixed" },
        ],
      },
    ],
    workflowCommentIds: ["c-wf", "rc-wf-reply"],
  });
  assert.equal(onlyBotsAndRecordedSelf.intervened, false);

  const humanReplyV1 = mod.detectHumanIntervention({
    reviews: [],
    issueComments: [],
    reviewThreads: [
      {
        id: "t-bot",
        rootAuthorLogin: "sourcery-ai",
        rootCommentId: "rc-1",
        comments: [
          { id: "rc-1", authorLogin: "sourcery-ai", body: "nit" },
          { id: "rc-human-reply", authorLogin: "Artic0din", body: "Looks fine" },
        ],
      },
    ],
    workflowCommentIds: ["rc-wf-reply"],
  });
  assert.equal(humanReplyV1.intervened, true);

  const humanReplyV2 = mod.detectHumanIntervention({
    reviews: [],
    issueComments: [],
    reviewThreads: [
      {
        id: "t-bot",
        rootAuthorLogin: "sourcery-ai",
        rootCommentId: "rc-1",
        comments: [
          { id: "rc-1", authorLogin: "sourcery-ai", body: "nit" },
          { id: "rc-human-reply", authorLogin: "Artic0din", body: "STOP do not merge yet" },
        ],
      },
    ],
    workflowCommentIds: ["rc-wf-reply"],
  });
  assert.equal(humanReplyV2.intervened, true);
  assert.notEqual(humanReplyV1.activityFingerprint, humanReplyV2.activityFingerprint);

  // The workflow never edits its own comments, so an edited one means the owner changed it.
  for (const where of ["issueComment", "threadReply"]) {
    const editedAt = "2026-11-29T09:00:00Z";
    const edited = mod.detectHumanIntervention({
      reviews: [],
      issueComments:
        where === "issueComment"
          ? [{ id: "c-wf", authorLogin: "Example-Owner", body: "Do not merge", editedAt }]
          : [],
      reviewThreads:
        where === "threadReply"
          ? [
              {
                id: "t-bot",
                rootAuthorLogin: "sourcery-ai",
                rootCommentId: "rc-1",
                comments: [
                  { id: "rc-1", authorLogin: "sourcery-ai", body: "nit" },
                  { id: "rc-wf-reply", authorLogin: "Example-Owner", body: "Do not merge", editedAt },
                ],
              },
            ]
          : [],
      workflowCommentIds: ["c-wf", "rc-wf-reply"],
    });
    assert.equal(edited.intervened, true, where);
  }
});

test("classifyPrAction enforces per-suite check keys, UNSTABLE+quota coverage, UNKNOWN/BLOCKED handling, and expected CI", () => {
  const base = {
    state: "OPEN",
    headRefOid: "abc123",
    mergeStateStatus: "CLEAN",
    baseOverlapsPrFiles: false,
    checksPending: 0,
    checksPassing: 2,
    checksFailingRealCount: 0,
    checksQuotaBlockedKeys: [],
    unresolvedBotThreadCount: 0,
    unresolvedTotalThreads: 0,
    humanIntervened: false,
    listingIncomplete: false,
    expectsCiChecks: true,
    quotaVerifiedCheckKeysForSha: [],
    requiredCiChecks: [],
    actionsChecks: [],
  };

  assert.equal(mod.classifyPrAction(base), "ready_to_merge");
  assert.equal(mod.classifyPrAction({ ...base, listingIncomplete: true }), "listing_incomplete");
  assert.equal(mod.classifyPrAction({ ...base, mergeStateStatus: "UNKNOWN" }), "waiting_mergeability");
  assert.equal(mod.classifyPrAction({ ...base, mergeStateStatus: "BLOCKED" }), "blocked_by_protection");
  assert.equal(mod.classifyPrAction({ ...base, checksPassing: 0, expectsCiChecks: true }), "waiting_checks");
  assert.equal(mod.classifyPrAction({ ...base, checksPassing: 0, expectsCiChecks: false }), "ready_to_merge");

  assert.notEqual(
    mod.buildCheckRunKey("github-actions", "build", 101),
    mod.buildCheckRunKey("github-actions", "build", 202)
  );
  assert.equal(
    mod.classifyPrAction({
      ...base,
      mergeStateStatus: "UNSTABLE",
      checksQuotaBlockedKeys: [mod.buildCheckRunKey("github-actions", "Tenant rules", 101)],
      quotaVerifiedCheckKeysForSha: [mod.buildCheckRunKey("github-actions", "Tenant rules", 101)],
    }),
    "ready_to_merge"
  );
  assert.equal(
    mod.classifyPrAction({
      ...base,
      mergeStateStatus: "UNSTABLE",
      checksQuotaBlockedKeys: [],
      quotaVerifiedCheckKeysForSha: [],
    }),
    "needs_fix"
  );
});

test("classifyPrAction refuses to merge unless every required GitHub Actions job succeeded on the head", () => {
  const required = ["Hassfest Validation", "HACS Validation", "Dependency Version Validation"];
  const ok = (name) => ({ name, conclusion: "success" });
  // Replays hass-airtouch PR #27: only the Copilot reviewer reported under github-actions.
  const pr27 = {
    state: "OPEN",
    headRefOid: "075caf3001fefa7a91bb38fdaa0ed1f29614550b",
    mergeStateStatus: "CLEAN",
    baseOverlapsPrFiles: false,
    checksPending: 0,
    checksPassing: 3,
    checksFailingRealCount: 0,
    checksQuotaBlockedKeys: [],
    unresolvedBotThreadCount: 0,
    unresolvedTotalThreads: 0,
    humanIntervened: false,
    listingIncomplete: false,
    expectsCiChecks: true,
    quotaVerifiedCheckKeysForSha: [],
    requiredCiChecks: required,
    actionsChecks: [ok("copilot-pull-request-reviewer")],
  };
  assert.equal(mod.classifyPrAction(pr27), "waiting_checks");
  assert.equal(mod.classifyPrAction({ ...pr27, actionsChecks: required.map(ok) }), "ready_to_merge");

  // Skipped or neutral required jobs did not test anything.
  for (const conclusion of ["skipped", "neutral"]) {
    assert.equal(
      mod.classifyPrAction({
        ...pr27,
        actionsChecks: [ok("Hassfest Validation"), ok("HACS Validation"), { name: "Dependency Version Validation", conclusion }],
      }),
      "waiting_checks"
    );
  }

  // Verified quota coverage satisfies a required job only for that exact Actions job name.
  const partial = [ok("Hassfest Validation"), ok("HACS Validation")];
  const exact = mod.buildCheckRunKey("github-actions", "Dependency Version Validation", 7);
  assert.equal(
    mod.classifyPrAction({ ...pr27, actionsChecks: partial, checksQuotaBlockedKeys: [exact], quotaVerifiedCheckKeysForSha: [exact] }),
    "ready_to_merge"
  );
  assert.equal(
    mod.classifyPrAction({ ...pr27, actionsChecks: partial, checksQuotaBlockedKeys: [exact], quotaVerifiedCheckKeysForSha: [] }),
    "quota_fallback"
  );
  const lookalike = mod.buildCheckRunKey("github-actions", "Other job ::Dependency Version Validation", 7);
  assert.equal(
    mod.classifyPrAction({ ...pr27, actionsChecks: partial, checksQuotaBlockedKeys: [lookalike], quotaVerifiedCheckKeysForSha: [lookalike] }),
    "waiting_checks"
  );
  const otherApp = mod.buildCheckRunKey("sourcery-ai", "Dependency Version Validation", 7);
  assert.equal(
    mod.classifyPrAction({ ...pr27, actionsChecks: partial, checksQuotaBlockedKeys: [otherApp], quotaVerifiedCheckKeysForSha: [otherApp] }),
    "waiting_checks"
  );
});

test("actionsJobNeverRan requires an explicit, matching, failed job record with no runner and no steps", () => {
  const blocked = { id: 137749515399, conclusion: "failure", runner_id: 0, runner_name: "", steps: [] };
  // almanac "Tenant rules": billing-blocked, timestamps 2s apart.
  assert.equal(mod.actionsJobNeverRan(blocked, 137749515399), true);
  assert.equal(mod.actionsJobNeverRan({ ...blocked, runner_id: null, runner_name: null }, 137749515399), true);
  // hass-airtouch "HACS Validation" really ran and failed.
  assert.equal(
    mod.actionsJobNeverRan(
      { id: 141271598324, conclusion: "failure", runner_id: 1000083287, runner_name: "GitHub Actions 1000083287", steps: [{}, {}, {}, {}, {}, {}] },
      141271598324
    ),
    false
  );
  assert.equal(mod.actionsJobNeverRan({ ...blocked, runner_id: 42, runner_name: "self-hosted" }, 137749515399), false);
  assert.equal(mod.actionsJobNeverRan({ ...blocked, steps: [{}] }, 137749515399), false);
  // almanac job 130248703747: concurrency-cancelled, also no runner and no steps.
  assert.equal(mod.actionsJobNeverRan({ ...blocked, id: 130248703747, conclusion: "cancelled" }, 130248703747), false);
  // Incomplete or mismatched responses prove nothing.
  assert.equal(mod.actionsJobNeverRan({}, 137749515399), false);
  assert.equal(mod.actionsJobNeverRan({ ...blocked, steps: null }, 137749515399), false);
  assert.equal(mod.actionsJobNeverRan(blocked, 999), false);
});

test("isActionsQuotaError only accepts the billing diagnostic as a message of its own", () => {
  const billing =
    "The job was not started because recent account payments have failed or your spending limit needs to be increased. Please check the 'Billing & plans' section in your settings";
  assert.equal(mod.isActionsQuotaError(`Some title\n${billing}`, "github-actions", true), true);
  // A workflow-controlled concurrency group can't smuggle the phrase in mid-message.
  assert.equal(
    mod.isActionsQuotaError(`Canceling since a higher priority waiting request for '${billing}' exists`, "github-actions", true),
    false
  );
});

test("parseWorkerConfig builds hosts in order, expands ~ paths, and joins guidance lines", () => {
  const raw = {
    ownerLogin: "example-owner",
    hosts: [
      { key: "a", label: "A", environmentId: "env-a", sshAlias: "a" },
      { key: "b", label: "B", environmentId: "env-b", sshAlias: "b" },
    ],
    repos: [
      {
        repo: "example-owner/example",
        shortName: "example",
        localPath: "~/Projects/example",
        baseBranch: "main",
        isFork: false,
        expectsCiChecks: true,
        requiredCiChecks: ["test"],
        drainBacklog: false,
        dailyCap: 2,
        preferredHost: "b",
        requiredTools: ["gh"],
        githubDeletesBranchOnMerge: true,
        repoGuidance: ["line one", "line two"],
        localChecks: ["make test"],
      },
    ],
  };
  const cfg = mod.parseWorkerConfig(raw);
  assert.equal(cfg.ownerLogin, "example-owner");
  assert.deepEqual(cfg.hostOrder, ["a", "b"]);
  assert.equal(cfg.hosts.b.environmentId, "env-b");
  const repo = cfg.repos["example-owner/example"];
  assert.ok(repo.localPath.endsWith("/Projects/example") && !repo.localPath.startsWith("~"));
  assert.equal(repo.repoGuidance, "line one\nline two");
  assert.equal(repo.preferredHost, "b");
  // Slugs are stored lowercased so run keys, caps and locks can't split on a case-only edit.
  const mixed = mod.parseWorkerConfig({ ...raw, repos: [{ ...raw.repos[0], repo: "Example-Owner/Example" }] });
  assert.deepEqual(Object.keys(mixed.repos), ["example-owner/example"]);
  // Leases key on the environment, so renaming a host key keeps the same lease.
  assert.equal(mod.hostLeaseKey({ environmentId: "ENV-A" }), mod.hostLeaseKey({ environmentId: "env-a" }));

  const bad = (mutate, pattern) => {
    const copy = structuredClone(raw);
    mutate(copy);
    assert.throws(() => mod.parseWorkerConfig(copy), pattern);
  };
  bad((c) => delete c.ownerLogin, /root\.ownerLogin must be a non-empty string/);
  bad((c) => (c.hosts = []), /root\.hosts must be a non-empty array/);
  bad((c) => c.hosts.push({ ...c.hosts[0] }), /hosts\[2\]\.key duplicates host "a"/);
  bad((c) => (c.repos[0].repo = "not-a-slug"), /repos\[0\]\.repo must be "owner\/name"/);
  bad((c) => (c.repos[0].preferredHost = "missing"), /repos\[0\]\.preferredHost must be null or a configured host key/);
  bad((c) => (c.repos[0].dailyCap = 0), /repos\[0\]\.dailyCap must be a positive integer/);
  bad((c) => (c.repos[0].requiredCiChecks = "test"), /repos\[0\]\.requiredCiChecks must be an array/);
  bad((c) => (c.repos[0].isFork = "no"), /repos\[0\]\.isFork must be true or false/);
  // Without named jobs, any successful review-bot check would satisfy CI.
  bad((c) => (c.repos[0].requiredCiChecks = []), /repos\[0\]\.requiredCiChecks must name at least one job when expectsCiChecks is true/);
  assert.doesNotThrow(() =>
    mod.parseWorkerConfig({ ...raw, repos: [{ ...raw.repos[0], expectsCiChecks: false, requiredCiChecks: [] }] })
  );
  bad(
    (c) => c.hosts.push({ key: "c", label: "C", environmentId: "ENV-A", sshAlias: "c" }),
    /hosts\[2\]\.environmentId duplicates another host's environment "ENV-A"/
  );
  bad(
    (c) => c.repos.push({ ...c.repos[0], repo: "Example-Owner/Example" }),
    /repos\[1\]\.repo duplicates "example-owner\/example"/
  );
  bad((c) => (c.repos[0].localPath = "~/Projects/O'Brien"), /repos\[0\]\.localPath must not contain quotes/);
  bad((c) => (c.repos[0].localPath = "Projects/example"), /repos\[0\]\.localPath must be absolute or start with ~\//);
  bad((c) => (c.repos[0].localPath = "~/Projects/$(rm -rf x)"), /repos\[0\]\.localPath must not contain quotes/);
  bad((c) => (c.repos[0].requiredTools = ["gh; rm -rf x"]), /repos\[0\]\.requiredTools must be plain command names/);
  // Spaces stay legal: the path is double-quoted inside the preflight command.
  assert.doesNotThrow(() =>
    mod.parseWorkerConfig({ ...raw, repos: [{ ...raw.repos[0], localPath: "~/My Projects/example" }] })
  );
});

test("classifyQuotaFallback separates covered runs, real local failures and validation blockers", () => {
  const head = "abc123";
  const done = (value) => ({
    outcome: "done",
    value: { headSha: head, environmentBlocked: false, coveredChecks: [], summary: "", ...value },
  });
  assert.equal(mod.classifyQuotaFallback(done({ passed: true }), head), "covered");
  assert.equal(mod.classifyQuotaFallback(done({ passed: false, summary: "pytest: 2 failed" }), head), "local_failure");
  // A missing tool or service is not a code failure, so it must not reach the fix agent.
  assert.equal(
    mod.classifyQuotaFallback(done({ passed: false, environmentBlocked: true, summary: "no postgres" }), head),
    "blocked"
  );
  // An agent timeout or a validation of another commit proves nothing about the code.
  assert.equal(mod.classifyQuotaFallback({ outcome: "failed", reason: "timed out" }, head), "blocked");
  assert.equal(mod.classifyQuotaFallback(done({ passed: true, headSha: "old999" }), head), "blocked");
  assert.equal(mod.classifyQuotaFallback(done({ passed: false, headSha: "old999" }), head), "blocked");
});

test("hasReadyLabel matches the opt-in label case-insensitively", () => {
  assert.equal(mod.hasReadyLabel(["bug", "Ready-For-Agent"]), true);
  assert.equal(mod.hasReadyLabel(["bug"]), false);
  assert.equal(mod.hasReadyLabel([]), false);
});

test("matchOpenPrForIssue finds a PR by closing reference, body keyword or branch name", () => {
  const prs = [
    { number: 1, url: "u1", body: "Unrelated", headRefName: "misc-a", closingIssuesReferences: [{ number: 9 }] },
    { number: 2, url: "u2", body: "Fixes #42", headRefName: "misc" },
    { number: 3, url: "u3", body: "", headRefName: "fix/77-timer" },
  ];
  assert.equal(mod.matchOpenPrForIssue(prs, 9), "u1");
  assert.equal(mod.matchOpenPrForIssue(prs, 42), "u2");
  assert.equal(mod.matchOpenPrForIssue(prs, 77), "u3");
  assert.equal(mod.matchOpenPrForIssue(prs, 4), null);
  assert.equal(mod.matchOpenPrForIssue(prs, 7), null);
});

test("buildPreflightScript accepts real checkouts and linked worktrees, and rejects bogus .git", () => {
  const bounded = { encoding: "utf8", timeout: 20_000, maxBuffer: 1024 * 1024 };
  const run = (localPath, requiredTools = []) =>
    execFileSync("sh", ["-c", mod.buildPreflightScript({ localPath, requiredTools })], bounded).trim();
  const git = (cwd, ...args) =>
    execFileSync("git", ["-C", cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgSign=false", ...args], bounded);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "rfa-preflight-"));
  try {
    const repoDir = path.join(root, "repo");
    fs.mkdirSync(repoDir);
    git(repoDir, "init", "-q");
    git(repoDir, "commit", "-q", "--allow-empty", "-m", "init");
    for (const requiredTools of [[], ["sh"]]) {
      assert.equal(run(repoDir, requiredTools), "OK", JSON.stringify(requiredTools));
    }

    // A linked worktree's .git is a file that git resolves.
    const linked = path.join(root, "linked");
    git(repoDir, "worktree", "add", "-q", "--detach", linked);
    assert.ok(fs.statSync(path.join(linked, ".git")).isFile());
    assert.equal(run(linked), "OK");

    // A plain subdirectory of a checkout is not that checkout.
    const subdir = path.join(repoDir, "nested");
    fs.mkdirSync(subdir);
    assert.throws(() => run(subdir), (err) => err.status === 11);

    // A .git file pointing nowhere is not a usable checkout.
    const bogus = path.join(root, "bogus");
    fs.mkdirSync(bogus);
    fs.writeFileSync(path.join(bogus, ".git"), "gitdir: /nonexistent/worktree\n");
    assert.throws(() => run(bogus), (err) => err.status === 11);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

if (failures > 0) {
  console.error(`${failures} test(s) failed`);
  process.exit(1);
}
