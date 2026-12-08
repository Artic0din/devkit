import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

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

let stepDepth = 0;
const storeState = new Map();
let stepOverrides = {};
let recordedAsks = [];
let recordedAgents = [];

const runGen = async (genFn) => {
  const iter = genFn();
  let stepRes = iter.next();
  while (!stepRes.done) {
    const val = await resolveEff(stepRes.value);
    stepRes = iter.next(val);
  }
  return stepRes.value;
};

const resolveEff = async (eff) => {
  if (!eff || typeof eff !== "object") return eff;
  if (eff._tag === "gen") return runGen(eff.f);
  if (eff._tag === "sync") return eff.f();
  if (eff._tag === "tryPromise") return eff.f();
  if (eff._tag === "skip") throw { _skipped: true, reason: eff.reason };
  if (eff._tag === "stop") throw { _stopped: true, reason: eff.reason };
  if (eff._tag === "store") {
    if (stepDepth <= 0) {
      throw new Error(`T3.store.${eff.op} called outside a step()`);
    }
    return eff.f();
  }
  if (eff._tag === "step") {
    if (Object.prototype.hasOwnProperty.call(stepOverrides, eff.name)) {
      return stepOverrides[eff.name](eff);
    }
    stepDepth += 1;
    try {
      return await resolveEff(eff.eff);
    } finally {
      stepDepth -= 1;
    }
  }
  if (eff._tag === "ask") {
    recordedAsks.push(eff);
    return eff.answer ?? { _tag: "None" };
  }
  if (eff._tag === "agent") {
    recordedAgents.push(eff);
    return { outcome: "done", value: { rootCause: "mock", nextAction: "fix" }, thread: "t-1" };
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
  isSome: (x) => x != null && x._tag === "Some",
  getOrUndefined: (x) => (x && x._tag === "Some" ? x.value : undefined),
};
globalThis.Duration = {};
globalThis.Schedule = { exponential: (d) => ({ _tag: "exponential", d }) };

const stepFn = Object.assign((name, opts, eff) => makeEff("step", { name, opts, eff }), {
  try: (name, opts, eff) => makeEff("step", { name, opts, eff, try: true }),
});
const agentFn = Object.assign((name, opts) => makeEff("agent", { name, opts }), {
  try: (name, opts) => makeEff("agent", { name, opts, try: true }),
});

let nextAskAnswer = { _tag: "None" };

globalThis.T3 = {
  workflow: (name, options, body) => ({ name, version: options.version, body }),
  step: stepFn,
  agent: agentFn,
  ask: (name, opts) => makeEff("ask", { name, opts, answer: nextAskAnswer }),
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
      get: makeEff("store", {
        op: "get",
        f: () => (storeState.has(key) ? { _tag: "Some", value: storeState.get(key) } : { _tag: "None" }),
      }),
      set: (val) =>
        makeEff("store", {
          op: "set",
          f: () => {
            storeState.set(key, val);
          },
        }),
      delete: makeEff("store", {
        op: "delete",
        f: () => {
          storeState.delete(key);
        },
      }),
    }),
    entries: () => makeEff("store", { op: "entries", f: () => [...storeState.entries()] }),
    transaction: (eff) => makeEff("store", { op: "transaction", f: () => resolveEff(eff) }),
  },
  every: (interval) => ({ _trigger: "every", interval }),
  daily: (time, opts) => ({ _trigger: "daily", time, opts }),
  webhook: (name, opts) => ({ _trigger: "webhook", name, opts }),
  Tick: makeSchema("Tick"),
};

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const prSweep = await import(pathToFileURL(path.join(repoRoot, "workflows/t3/morning-pr-ci-sweep.ts")).href);
const driftSweep = await import(pathToFileURL(path.join(repoRoot, "workflows/t3/fleet-drift-issue-sweep.ts")).href);
const dockhand = await import(pathToFileURL(path.join(repoRoot, "workflows/t3/dockhand-git-deploy.ts")).href);
const silo = await import(pathToFileURL(path.join(repoRoot, "workflows/t3/silo-contract-sync.ts")).href);

// 1. morning-pr-ci-sweep individual billing verification, P0 security pinning, billing-only reporting & fingerprinting
{
  const cfg = prSweep.parseSweepConfig({
    owners: ["OwnerA", "OrgB"],
    ignoredCheckNames: ["Advisory Bot"],
    ignoredRepoChecks: { "OrgB/private-repo": ["hacs"] },
    maxItemsPerGroup: 5,
  });

  // Verify individual job-never-started + scheduler diagnostic check
  assert.equal(
    prSweep.actionsJobNeverRan({ id: 101, conclusion: "failure", runner_id: 0, runner_name: "", steps: [] }, 101),
    true
  );
  assert.equal(
    prSweep.actionsJobNeverRan(
      { id: 102, conclusion: "failure", runner_id: 42, runner_name: "GitHub Actions 1", steps: [{ name: "test" }] },
      102
    ),
    false
  );
  assert.equal(
    prSweep.isActionsQuotaError(
      "The job was not started because recent account payments have failed or your spending limit needs to be increased.",
      "github-actions",
      true
    ),
    true
  );
  // Workflow-controlled annotation text on a job that actually ran must NOT be suppressed as billing
  assert.equal(
    prSweep.isActionsQuotaError(
      "Error: account payments have failed in test fixture",
      "github-actions",
      false
    ),
    false
  );

  // Two failing Actions checks in the SAME repo: job 13 never ran (billing), job 15 ran and failed (real CI failure!)
  const prs = [
    {
      repository: "OrgB/blog",
      number: 28,
      title: "Update deps",
      url: "https://github.com/OrgB/blog/pull/28",
      author: "OwnerA",
      isDraft: false,
      updatedAt: "2026-11-29T00:00:00Z",
      headRefOid: "aaa111",
      mergeStateStatus: "UNSTABLE",
      reviewDecision: null,
      unresolvedThreadCount: 0,
      checks: [
        { name: "Secret scan", status: "COMPLETED", conclusion: "FAILURE", appSlug: "github-actions", databaseId: 10 },
      ],
    },
    {
      repository: "OrgB/private-repo",
      number: 10,
      title: "Bump foo",
      url: "https://github.com/OrgB/private-repo/pull/10",
      author: "dependabot[bot]",
      isDraft: false,
      updatedAt: "2026-12-06T00:00:00Z",
      headRefOid: "bbb222",
      mergeStateStatus: "CLEAN",
      reviewDecision: null,
      unresolvedThreadCount: 0,
      checks: [
        { name: "hacs", status: "COMPLETED", conclusion: "FAILURE", appSlug: "github-actions", databaseId: 11 },
        { name: "Advisory Bot", status: "COMPLETED", conclusion: "FAILURE", appSlug: "kody", databaseId: 12 },
      ],
    },
    {
      repository: "OwnerA/app",
      number: 5,
      title: "Actions blocked PR",
      url: "https://github.com/OwnerA/app/pull/5",
      author: "OwnerA",
      isDraft: false,
      updatedAt: "2026-12-06T01:00:00Z",
      headRefOid: "ccc333",
      mergeStateStatus: "UNSTABLE",
      reviewDecision: null,
      unresolvedThreadCount: 2,
      checks: [
        { name: "Unit tests", status: "COMPLETED", conclusion: "FAILURE", appSlug: "github-actions", databaseId: 13 },
      ],
    },
    {
      repository: "OwnerA/app",
      number: 6,
      title: "Real CI failure in same repo",
      url: "https://github.com/OwnerA/app/pull/6",
      author: "OwnerA",
      isDraft: false,
      updatedAt: "2026-12-06T01:30:00Z",
      headRefOid: "ccc444",
      mergeStateStatus: "UNSTABLE",
      reviewDecision: null,
      unresolvedThreadCount: 0,
      checks: [
        { name: "Lint", status: "COMPLETED", conclusion: "FAILURE", appSlug: "github-actions", databaseId: 15 },
      ],
    },
    {
      repository: "OrgB/blog",
      number: 27,
      title: "External integration",
      url: "https://github.com/OrgB/blog/pull/27",
      author: "posthog-bot",
      isDraft: false,
      updatedAt: "2026-12-05T00:00:00Z",
      headRefOid: "ddd444",
      mergeStateStatus: "CLEAN",
      reviewDecision: null,
      unresolvedThreadCount: 0,
      checks: [
        { name: "Build", status: "COMPLETED", conclusion: "SUCCESS", appSlug: "github-actions", databaseId: 14 },
      ],
    },
    {
      repository: "OwnerA/truncated-pr",
      number: 7,
      title: "Incomplete coverage must not be ready",
      url: "https://github.com/OwnerA/truncated-pr/pull/7",
      author: "OwnerA",
      isDraft: false,
      updatedAt: "2026-12-06T03:00:00Z",
      headRefOid: "fff666",
      mergeStateStatus: "CLEAN",
      reviewDecision: null,
      unresolvedThreadCount: 0,
      checks: [],
      incompleteCoverage: true,
      coverageNote: "reviewThreads truncated",
    },
  ];

  const billingKeys = prSweep.detectBillingHaltedChecks(prs, (args) => {
    const endpoint = args[1] ?? "";
    if (endpoint.endsWith("/actions/jobs/13")) {
      return JSON.stringify({ id: 13, conclusion: "failure", runner_id: 0, runner_name: "", steps: [] });
    }
    if (endpoint.endsWith("/check-runs/13/annotations")) {
      return "The job was not started because recent account payments have failed or your spending limit needs to be increased.\n";
    }
    if (endpoint.endsWith("/actions/jobs/15")) {
      return JSON.stringify({ id: 15, conclusion: "failure", runner_id: 99, runner_name: "ubuntu", steps: [{ name: "lint" }] });
    }
    return JSON.stringify({ id: 999, conclusion: "failure", runner_id: 1, runner_name: "r", steps: [{ name: "x" }] });
  });
  assert.ok(billingKeys.has("OwnerA/app#13"));
  assert.ok(!billingKeys.has("OwnerA/app#15"), "real failing job in same repo must not be marked billing-halted");

  const digest = prSweep.classifyPullRequests(prs, cfg, billingKeys);
  assert.equal(digest.securityFailures.length, 1);
  assert.equal(digest.billingHaltedPrCount, 1);
  assert.equal(digest.failingCi.length, 1);
  assert.equal(digest.failingCi[0].number, 6);
  assert.equal(digest.readyToMerge.length, 1);
  assert.equal(digest.readyToMerge[0].number, 10);
  assert.equal(digest.untrustedThirdParty.length, 1);
  assert.equal(digest.reviewWaiting.some((r) => r.number === 7), true, "incomplete coverage PR must not be readyToMerge");

  // Billing-only digest must be actionable and fingerprint per PR
  const billingOnlyA = prSweep.classifyPullRequests(
    [
      {
        repository: "OwnerA/app",
        number: 50,
        title: "Billing only 1",
        url: "https://github.com/OwnerA/app/pull/50",
        author: "OwnerA",
        isDraft: false,
        updatedAt: "2026-12-06T00:00:00Z",
        headRefOid: "sha1",
        mergeStateStatus: "UNSTABLE",
        reviewDecision: null,
        unresolvedThreadCount: 0,
        checks: [{ name: "CI", status: "COMPLETED", conclusion: "FAILURE", appSlug: "github-actions", databaseId: 500 }],
      },
    ],
    cfg,
    new Set(["OwnerA/app#500"])
  );
  assert.equal(prSweep.hasActionableItems(billingOnlyA), true, "billing-only digest must be actionable");
  const billingOnlyB = prSweep.classifyPullRequests(
    [
      {
        repository: "OwnerA/app",
        number: 51,
        title: "Billing only 2",
        url: "https://github.com/OwnerA/app/pull/51",
        author: "OwnerA",
        isDraft: false,
        updatedAt: "2026-12-06T01:00:00Z",
        headRefOid: "sha2",
        mergeStateStatus: "UNSTABLE",
        reviewDecision: null,
        unresolvedThreadCount: 0,
        checks: [{ name: "CI", status: "COMPLETED", conclusion: "FAILURE", appSlug: "github-actions", databaseId: 501 }],
      },
    ],
    cfg,
    new Set(["OwnerA/app#501"])
  );
  assert.notEqual(
    prSweep.computeDigestFingerprint(billingOnlyA),
    prSweep.computeDigestFingerprint(billingOnlyB),
    "different billing-halted PRs in same repo must produce distinct fingerprints"
  );

  const md = prSweep.formatDigestMarkdown(billingOnlyA, 5);
  assert.match(md, /GitHub Actions Billing Halted/);
  assert.match(md, /OwnerA\/app#50/);

  // Security checks cannot be silenced by ignoredCheckNames; REVIEW_REQUIRED, EXPECTED, CANCELLED handled properly
  const edgeCfg = prSweep.parseSweepConfig({
    owners: ["OwnerA"],
    ignoredCheckNames: ["Secret scan"],
  });
  const edgeDigest = prSweep.classifyPullRequests(
    [
      {
        repository: "OwnerA/sec",
        number: 1,
        title: "Ignored security check must still be P0",
        url: "https://github.com/OwnerA/sec/pull/1",
        author: "OwnerA",
        isDraft: false,
        updatedAt: "2026-12-06T00:00:00Z",
        headRefOid: "s1",
        mergeStateStatus: "UNSTABLE",
        reviewDecision: null,
        unresolvedThreadCount: 0,
        checks: [{ name: "Secret scan", status: "COMPLETED", conclusion: "FAILURE", appSlug: "github-actions", databaseId: 1 }],
      },
      {
        repository: "OwnerA/rev",
        number: 2,
        title: "Needs required approval",
        url: "https://github.com/OwnerA/rev/pull/2",
        author: "OwnerA",
        isDraft: false,
        updatedAt: "2026-12-06T00:00:00Z",
        headRefOid: "s2",
        mergeStateStatus: "CLEAN",
        reviewDecision: "REVIEW_REQUIRED",
        unresolvedThreadCount: 0,
        checks: [{ name: "CI", status: "COMPLETED", conclusion: "SUCCESS", appSlug: "github-actions", databaseId: 2 }],
      },
      {
        repository: "OwnerA/can",
        number: 3,
        title: "Cancelled job",
        url: "https://github.com/OwnerA/can/pull/3",
        author: "OwnerA",
        isDraft: false,
        updatedAt: "2026-12-06T00:00:00Z",
        headRefOid: "s3",
        mergeStateStatus: "UNSTABLE",
        reviewDecision: null,
        unresolvedThreadCount: 0,
        checks: [{ name: "Build", status: "COMPLETED", conclusion: "CANCELLED", appSlug: "github-actions", databaseId: 3 }],
      },
    ],
    edgeCfg
  );
  assert.equal(edgeDigest.securityFailures.length, 1);
  assert.equal(edgeDigest.reviewWaiting.length, 1);
  assert.equal(edgeDigest.reviewWaiting[0].number, 2);
  assert.equal(edgeDigest.failingCi.length, 1);
  assert.equal(edgeDigest.failingCi[0].number, 3);
  assert.equal(edgeDigest.readyToMerge.length, 0);

  // Brief frames untrusted PR metadata strictly as JSON data
  const brief = prSweep.buildInvestigationBrief(digest.failingCi[0]);
  assert.match(brief, /```json/);
  assert.match(brief, /untrusted data/i);
}

// 2. Paginated GraphQL responses for PRs (nested threads + checks) and Issues (nested labels + search truncation)
{
  const fetchedPrs = prSweep.fetchOpenPrsForOwners(["OwnerA"], (args) => {
    const queryArg = args.find((a) => a.startsWith("query=")) ?? "";
    const cursorArg = args.find((a) => a.startsWith("cursor=")) ?? "";
    if (queryArg.includes("reviewThreads(first: 100, after:")) {
      return JSON.stringify({
        data: {
          repository: {
            pullRequest: {
              reviewThreads: {
                pageInfo: { hasNextPage: false, endCursor: null },
                nodes: [{ isResolved: false }],
              },
            },
          },
        },
      });
    }
    if (queryArg.includes("contexts(first: 100, after: $cursor)")) {
      assert.ok(args.includes("oid=abc"), "check pagination must pin original headRefOid");
      return JSON.stringify({
        data: {
          repository: {
            object: {
              statusCheckRollup: {
                contexts: {
                  pageInfo: { hasNextPage: false, endCursor: null },
                  nodes: [
                    {
                      __typename: "CheckRun",
                      name: "Late Failing Check",
                      status: "COMPLETED",
                      conclusion: "FAILURE",
                      databaseId: 88,
                      checkSuite: { app: { slug: "github-actions" } },
                    },
                  ],
                },
              },
            },
          },
        },
      });
    }
    if (!cursorArg) {
      return JSON.stringify({
        data: {
          search: {
            issueCount: 1,
            pageInfo: { hasNextPage: false, endCursor: null },
            nodes: [
              {
                number: 42,
                title: "Large PR",
                url: "https://github.com/OwnerA/repo/pull/42",
                isDraft: false,
                updatedAt: "2026-12-06T00:00:00Z",
                headRefOid: "abc",
                mergeStateStatus: "CLEAN",
                reviewDecision: null,
                author: { login: "OwnerA" },
                repository: { nameWithOwner: "OwnerA/repo" },
                reviewThreads: {
                  pageInfo: { hasNextPage: true, endCursor: "t-page-2" },
                  nodes: [{ isResolved: true }],
                },
                commits: {
                  nodes: [
                    {
                      commit: {
                        statusCheckRollup: {
                          contexts: {
                            pageInfo: { hasNextPage: true, endCursor: "c-page-2" },
                            nodes: [
                              {
                                __typename: "CheckRun",
                                name: "Page 1 Pass",
                                status: "COMPLETED",
                                conclusion: "SUCCESS",
                                databaseId: 87,
                                checkSuite: { app: { slug: "github-actions" } },
                              },
                            ],
                          },
                        },
                      },
                    },
                  ],
                },
              },
            ],
          },
        },
      });
    }
    return JSON.stringify({ data: { search: { issueCount: 1, pageInfo: { hasNextPage: false }, nodes: [] } } });
  });
  assert.equal(fetchedPrs.prs.length, 1);
  assert.equal(fetchedPrs.prs[0].unresolvedThreadCount, 1, "paginated reviewThreads page 2 must be counted");
  assert.equal(fetchedPrs.prs[0].checks.length, 2, "paginated statusCheckRollup page 2 must be collected");
  assert.equal(fetchedPrs.coverageWarnings.length, 0);

  // Missing follow-up check page must mark PR incompleteCoverage (never readyToMerge)
  const missingPagePrs = prSweep.fetchOpenPrsForOwners(["OwnerA"], (args) => {
    const queryArg = args.find((a) => a.startsWith("query=")) ?? "";
    if (queryArg.includes("contexts(first: 100, after: $cursor)")) {
      return JSON.stringify({ data: { repository: { object: null } } });
    }
    return JSON.stringify({
      data: {
        search: {
          issueCount: 1,
          pageInfo: { hasNextPage: false, endCursor: null },
          nodes: [
            {
              number: 43,
              title: "Force-pushed mid-scan",
              url: "https://github.com/OwnerA/repo/pull/43",
              isDraft: false,
              updatedAt: "2026-12-06T00:00:00Z",
              headRefOid: "oldsha",
              mergeStateStatus: "CLEAN",
              reviewDecision: null,
              author: { login: "OwnerA" },
              repository: { nameWithOwner: "OwnerA/repo" },
              reviewThreads: { pageInfo: { hasNextPage: false, endCursor: null }, nodes: [] },
              commits: {
                nodes: [
                  {
                    commit: {
                      statusCheckRollup: {
                        contexts: { pageInfo: { hasNextPage: true, endCursor: "c2" }, nodes: [] },
                      },
                    },
                  },
                ],
              },
            },
          ],
        },
      },
    });
  });
  assert.equal(missingPagePrs.prs[0].incompleteCoverage, true, "missing follow-up check page must mark incompleteCoverage");
  assert.equal(missingPagePrs.coverageWarnings.length, 1);

  // Missing follow-up label page on issue must emit a coverage warning
  const missingLabels = driftSweep.fetchOpenIssues(["OwnerA"], 14, (args) => {
    const queryArg = args.find((a) => a.startsWith("query=")) ?? "";
    if (queryArg.includes("labels(first: 100, after:")) {
      return JSON.stringify({ data: { repository: { issue: null } } });
    }
    return JSON.stringify({
      data: {
        search: {
          issueCount: 1,
          pageInfo: { hasNextPage: false, endCursor: null },
          nodes: [
            {
              number: 10,
              title: "Deleted mid-scan",
              url: "https://github.com/OwnerA/repo/issues/10",
              updatedAt: "2026-12-06T00:00:00Z",
              repository: { nameWithOwner: "OwnerA/repo" },
              labels: { pageInfo: { hasNextPage: true, endCursor: "l2" }, nodes: [{ name: "bug" }] },
            },
          ],
        },
      },
    });
  });
  assert.equal(missingLabels.issues[0].labelsTruncated, true);
  assert.equal(missingLabels.coverageWarnings.length, 1);

  const fetchedIssues = driftSweep.fetchOpenIssues(["OwnerA"], 14, (args) => {
    const queryArg = args.find((a) => a.startsWith("query=")) ?? "";
    if (queryArg.includes("labels(first: 100, after:")) {
      return JSON.stringify({
        data: {
          repository: {
            issue: {
              labels: {
                pageInfo: { hasNextPage: false, endCursor: null },
                nodes: [{ name: "ready-for-agent" }],
              },
            },
          },
        },
      });
    }
    return JSON.stringify({
      data: {
        search: {
          issueCount: 5,
          pageInfo: { hasNextPage: false, endCursor: null },
          nodes: [
            {
              number: 9,
              title: "Many labels",
              url: "https://github.com/OwnerA/repo/issues/9",
              updatedAt: "2026-12-06T00:00:00Z",
              repository: { nameWithOwner: "OwnerA/repo" },
              labels: {
                pageInfo: { hasNextPage: true, endCursor: "l-page-2" },
                nodes: [{ name: "bug" }],
              },
            },
          ],
        },
      },
    });
  });
  assert.deepEqual(fetchedIssues.issues[0].labels, ["bug", "ready-for-agent"]);
  assert.equal(fetchedIssues.coverageWarnings.length, 1, "search count mismatch must emit coverage warning");
}

// 3. fleet-drift-issue-sweep agent-sweep TSV parser, T3 version normalization, and sshAlias validation
{
  const realSweepOut = [
    "worktree\tkeep\t5M\t/home/user/.t3/worktrees/app/t3-1\tactive in the last 10 days",
    "worktree\tkeep\t12M\t/home/user/.t3/worktrees/app/t3-2\tlocked",
    "worktree\tkeep\t4M\t/home/user/.t3/worktrees/app/t3-3\tignored file .env (could be secrets)",
    "branch\tremove\t-\tapp:feat/old\tmerged",
    "github\twarning\tapp\tmerged-PR lookup failed; squash merges were not recognised",
    "summary\tworktrees=0 branches=1 kept=3 reclaimable 0M",
  ].join("\n");
  const parsed = driftSweep.parseAgentSweepOutput(realSweepOut);
  assert.equal(parsed.totalCount, 5);
  assert.equal(parsed.blockedCount, 3, "locked, secret-ignored, and warning rows must count as blocked");

  assert.equal(driftSweep.normalizeT3Version("t3 v0.1.15-nightly.20261207.5851"), "0.1.15-nightly.20261207.5851");
  assert.equal(driftSweep.normalizeT3Version("0.1.15-nightly.20261207.5851"), "0.1.15-nightly.20261207.5851");

  assert.throws(
    () =>
      driftSweep.parseDriftConfig({
        owners: ["OwnerA"],
        hosts: [{ key: "bad", label: "Bad", sshAlias: "-oProxyCommand=evil", os: "linux" }],
      }),
    /must start with an alphanumeric/
  );

  // readyForAgentByRepo changes must alter the drift fingerprint, and sweepError/null service health must alert
  const fpQueue0 = driftSweep.computeDriftFingerprint(
    { scannedCount: 0, untriaged: [], readyForAgentByRepo: {}, coverageWarnings: [] },
    []
  );
  const fpQueue1 = driftSweep.computeDriftFingerprint(
    { scannedCount: 1, untriaged: [], readyForAgentByRepo: { "OwnerA/app": 1 }, coverageWarnings: [] },
    []
  );
  assert.notEqual(fpQueue0, fpQueue1, "ready-for-agent queue changes must change drift fingerprint");

  const errEval = driftSweep.evaluateHostHealth(
    {
      key: "io",
      label: "Io",
      reachable: true,
      error: null,
      diskFreeGb: 200,
      sqliteMb: 100,
      configBranch: "main",
      configDirtyCount: 0,
      sweepBlockedCount: 0,
      sweepTotalCount: 0,
      sweepError: "timeout after 30s",
      fleetSyncActive: null,
      t3ServiceHealthy: null,
      t3CliVersion: null,
      t3ServiceVersion: null,
    },
    null,
    { key: "io", label: "Io", sshAlias: null, os: "linux", diskFreeWarnGb: 15, diskDropWarnGb: 20, sqliteWarnMb: 2048 }
  );
  assert.ok(errEval.alerts.some((a) => a.includes("agent-sweep failed")));
  assert.ok(errEval.alerts.some((a) => a.includes("fleet-sync scheduler status")));
  assert.ok(errEval.alerts.some((a) => a.includes("T3 Code service health")));
}

// 4. Configured workflow execution in step-scope-enforcing harness (morning-pr-ci-sweep & fleet-drift-issue-sweep)
{
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "wf-exec-"));
  const prevEnv = process.env.T3CODE_WORKFLOWS;
  try {
    fs.mkdirSync(path.join(tmp, ".config"), { recursive: true });
    fs.writeFileSync(
      path.join(tmp, ".config", "morning-pr-ci-sweep.json"),
      JSON.stringify({
        owners: ["OwnerA"],
        maxItemsPerGroup: 5,
        escalationModel: {
          instanceId: "codex",
          model: "gpt-6.2-sol",
          options: [
            { id: "reasoningEffort", value: "high" },
            { id: "fastMode", value: true },
          ],
        },
        escalationProject: "/tmp/scratch",
      })
    );
    fs.writeFileSync(
      path.join(tmp, ".config", "fleet-drift-issue-sweep.json"),
      JSON.stringify({
        owners: ["OwnerA"],
        hosts: [{ key: "io", label: "Io", sshAlias: null, os: "linux" }],
      })
    );
    process.env.T3CODE_WORKFLOWS = tmp;

    // Run morning-pr-ci-sweep with real store steps and stubbed GitHub scan
    storeState.clear();
    recordedAsks = [];
    recordedAgents = [];
    nextAskAnswer = { _tag: "Some", value: { choice: "investigate-top-failure" } };
    stepOverrides = {
      "scan-open-prs": () => ({
        totalOpenNonDraft: 1,
        securityFailures: [],
        billingHaltedRepos: [],
        billingHaltedPrCount: 0,
        billingHaltedPrs: [],
        failingCi: [
          {
            repository: "OwnerA/app",
            number: 12,
            title: "Broken build",
            url: "https://github.com/OwnerA/app/pull/12",
            author: "OwnerA",
            headRefOid: "deadbeef",
            mergeStateStatus: "UNSTABLE",
            unresolvedThreadCount: 0,
            failingChecks: ["Unit tests"],
            reason: "Failed: Unit tests",
          },
        ],
        reviewWaiting: [],
        readyToMerge: [],
        untrustedThirdParty: [],
        coverageWarnings: [],
      }),
    };
    const prRes = await prSweep.morningPrCiSweepWorkflow.body({ forceReport: false, skipAsk: false }, { id: "r1" });
    assert.equal(prRes.escalated, true);
    assert.equal(recordedAgents.length, 1);
    assert.equal(recordedAgents[0].opts.runtimeMode, "approval-required");
    assert.equal(recordedAgents[0].opts.interactionMode, "plan");
    assert.deepEqual(recordedAgents[0].opts.model.options, [
      { id: "reasoningEffort", value: "high" },
      { id: "fastMode", value: true },
    ]);

    // Second identical run skips cleanly using persisted store snapshot
    let skipped = false;
    try {
      await prSweep.morningPrCiSweepWorkflow.body({ forceReport: false, skipAsk: false }, { id: "r2" });
    } catch (err) {
      skipped = Boolean(err && err._skipped);
    }
    assert.equal(skipped, true, "identical second sweep must skip");

    // Run fleet-drift-issue-sweep with real store steps and stubbed network/probe steps
    stepOverrides = {
      "scan-open-issues": () => ({
        scannedCount: 1,
        untriaged: [{ repository: "OwnerA/app", number: 1, title: "Bug", url: "https://github.com/OwnerA/app/issues/1" }],
        readyForAgentByRepo: {},
        coverageWarnings: [],
      }),
      "probe-fleet-hosts": () => [{ key: "io", label: "Io", diskFreeGb: 180.5, alerts: [] }],
    };
    nextAskAnswer = { _tag: "None" };
    const driftTimeoutRes = await driftSweep.fleetDriftIssueSweepWorkflow.body({ forceReport: false, skipAsk: false }, { id: "r3-timeout" });
    assert.match(driftTimeoutRes.summary, /OwnerA\/app#1/);
    assert.equal(storeState.get("fleet-drift-issue-sweep/last-state").diskByHost.io, 180.5, "timeout must still persist disk baseline");
    assert.equal(storeState.get("fleet-drift-issue-sweep/last-state").fingerprint, null, "timeout must leave fingerprint unadvanced");

    nextAskAnswer = { _tag: "Some", value: { choice: "acknowledge" } };
    const driftRes = await driftSweep.fleetDriftIssueSweepWorkflow.body({ forceReport: false, skipAsk: false }, { id: "r3" });
    assert.match(driftRes.summary, /OwnerA\/app#1/);
    assert.equal(storeState.get("fleet-drift-issue-sweep/last-state").diskByHost.io, 180.5);
    assert.equal(storeState.get("fleet-drift-issue-sweep/last-state").fingerprint, driftRes.fingerprint);
  } finally {
    stepOverrides = {};
    if (prevEnv === undefined) delete process.env.T3CODE_WORKFLOWS;
    else process.env.T3CODE_WORKFLOWS = prevEnv;
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

// 5. silo-contract-sync destination path validation (rejects tilde on remote overrides)
{
  assert.throws(
    () =>
      silo.parseSiloConfig({
        siloServerRepo: "~/server",
        augerTvosRepo: "~/tvos",
        augerTizenRepo: "~/tizen",
        tvosEnvironmentId: "env-1",
        tvosProject: "~/Projects/silo-apple",
      }),
    /not a tilde path/
  );
  assert.throws(
    () =>
      silo.parseSiloConfig({
        siloServerRepo: "~/server",
        augerTvosRepo: "~/tvos",
        augerTizenRepo: "~/tizen",
        tvosEnvironmentId: "env-1",
        tvosProject: "~other/Projects/silo-apple",
      }),
    /not a tilde path/
  );
  assert.throws(
    () =>
      silo.parseSiloConfig({
        siloServerRepo: "~/server",
        augerTvosRepo: "~/tvos",
        augerTizenRepo: "~/tizen",
        tvosServerRepo: "~/Projects/silo-server",
      }),
    /destination-host absolute path/
  );
  assert.throws(
    () =>
      silo.parseSiloConfig({
        siloServerRepo: "~/server",
        augerTvosRepo: "~/tvos",
        augerTizenRepo: "~/tizen",
        tvosEnvironmentId: "env-1",
      }),
    /requires both "tvosProject" and "tvosServerRepo"/
  );
  const validSilo = silo.parseSiloConfig({
    siloServerRepo: "~/server",
    augerTvosRepo: "~/tvos",
    augerTizenRepo: "~/tizen",
    tvosEnvironmentId: "env-1",
    tvosProject: "proj-uuid-123",
    tvosServerRepo: "/opt/repos/silo-server",
  });
  assert.equal(validSilo.tvosProject, "proj-uuid-123");
  assert.equal(validSilo.tvosServerRepo, "/opt/repos/silo-server");
}

// 6. dockhand-git-deploy Linux tokenFile (O_NOFOLLOW + fstat 0600/0400 + newline validation without echoing secret)
{
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "dh-tok-"));
  try {
    const goodFile = path.join(tmp, "token");
    fs.writeFileSync(goodFile, "test-token-value\n", { mode: 0o600 });
    fs.chmodSync(goodFile, 0o600);
    assert.equal(
      dockhand.readDockhandToken({ tokenFile: goodFile, tokenEnv: null, keychainService: null, keychainAccount: null }),
      "test-token-value"
    );

    const roFile = path.join(tmp, "ro-token");
    fs.writeFileSync(roFile, "ro-token-value\n", { mode: 0o400 });
    fs.chmodSync(roFile, 0o400);
    assert.equal(
      dockhand.readDockhandToken({ tokenFile: roFile, tokenEnv: null, keychainService: null, keychainAccount: null }),
      "ro-token-value"
    );

    const broadFile = path.join(tmp, "broad-token");
    fs.writeFileSync(broadFile, "secret\n", { mode: 0o644 });
    fs.chmodSync(broadFile, 0o644);
    assert.throws(
      () => dockhand.readDockhandToken({ tokenFile: broadFile, tokenEnv: null, keychainService: null, keychainAccount: null }),
      /0600 or 0400/
    );

    const symFile = path.join(tmp, "sym-token");
    fs.symlinkSync(goodFile, symFile);
    assert.throws(
      () => dockhand.readDockhandToken({ tokenFile: symFile, tokenEnv: null, keychainService: null, keychainAccount: null }),
      /regular non-symlink/
    );

    const badNewlineFile = path.join(tmp, "bad-newline-token");
    const secretSentinel = "SUPERSENSITIVE_PART1\nSUPERSENSITIVE_PART2";
    fs.writeFileSync(badNewlineFile, secretSentinel, { mode: 0o600 });
    fs.chmodSync(badNewlineFile, 0o600);
    assert.throws(
      () =>
        dockhand.readDockhandToken({
          tokenFile: badNewlineFile,
          tokenEnv: null,
          keychainService: null,
          keychainAccount: null,
        }),
      (err) => {
        assert.match(String(err.message), /Invalid Dockhand token format/);
        assert.ok(!String(err.message).includes("SUPERSENSITIVE"), "error must never echo secret value");
        return true;
      }
    );

    process.env.TEST_DOCKHAND_TOKEN_VAR = "env-token-value";
    assert.equal(
      dockhand.readDockhandToken({ tokenFile: null, tokenEnv: "TEST_DOCKHAND_TOKEN_VAR", keychainService: null, keychainAccount: null }),
      "env-token-value"
    );
    delete process.env.TEST_DOCKHAND_TOKEN_VAR;
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

// 11. morning-pr-ci-sweep GraphQL search page size stays bounded, preserves 1000-PR cap, and classifies transient errors
{
  const src = fs.readFileSync(path.join(repoRoot, "workflows/t3/morning-pr-ci-sweep.ts"), "utf8");
  const searchFirst = src.match(/search\(query:\s*\$searchQuery,\s*type:\s*ISSUE,\s*first:\s*(\d+)/);
  assert.ok(searchFirst, "PR_SEARCH_QUERY must declare search(first: N)");
  assert.ok(Number(searchFirst[1]) <= 25, `search(first: ${searchFirst[1]}) is too large for GitHub GraphQL`);
  const threadsFirst = src.match(/reviewThreads\(first:\s*(\d+)\)/);
  assert.ok(threadsFirst && Number(threadsFirst[1]) <= 50, "nested reviewThreads page size must be <= 50");
  const contextsFirst = src.match(/contexts\(first:\s*(\d+)\)/);
  assert.ok(contextsFirst && Number(contextsFirst[1]) <= 50, "nested contexts page size must be <= 50");

  assert.equal(prSweep.isTransientGhError({ stderr: "gh: HTTP 502" }), true);
  assert.equal(prSweep.isTransientGhError({ stderr: "gh: HTTP 503" }), true);
  assert.equal(prSweep.isTransientGhError({ stderr: "gh: HTTP 504" }), true);
  assert.equal(prSweep.isTransientGhError({ code: "ETIMEDOUT", stderr: "" }), true);
  assert.equal(prSweep.isTransientGhError({ stderr: "gh: HTTP 403" }), false);

  // Verify 501-PR search paginates past page 25 (preserves 1000-PR coverage at 20 PRs/page)
  let pageCalls = 0;
  const pagedRes = prSweep.fetchOpenPrsForOwners(["Artic0din"], (args) => {
    pageCalls += 1;
    const cursorArg = args.find((a) => a.startsWith("cursor="));
    const pageIndex = cursorArg ? Number(cursorArg.slice("cursor=".length)) : 0;
    const startNum = pageIndex * 20 + 1;
    const count = pageIndex === 25 ? 1 : 20;
    const nodes = Array.from({ length: count }, (_, idx) => {
      const num = startNum + idx;
      return {
        number: num,
        title: `PR ${num}`,
        url: `https://github.com/Artic0din/demo/pull/${num}`,
        isDraft: false,
        updatedAt: "2026-12-08T00:00:00Z",
        headRefOid: `sha${num}`,
        mergeStateStatus: "CLEAN",
        reviewDecision: null,
        author: { login: "Artic0din" },
        repository: { nameWithOwner: "Artic0din/demo" },
        reviewThreads: { pageInfo: { hasNextPage: false, endCursor: null }, nodes: [] },
        commits: {
          nodes: [
            {
              commit: {
                statusCheckRollup: {
                  contexts: { pageInfo: { hasNextPage: false, endCursor: null }, nodes: [] },
                },
              },
            },
          ],
        },
      };
    });
    return JSON.stringify({
      data: {
        search: {
          issueCount: 501,
          pageInfo: {
            hasNextPage: pageIndex < 25,
            endCursor: pageIndex < 25 ? String(pageIndex + 1) : null,
          },
          nodes,
        },
      },
    });
  });
  assert.equal(pageCalls, 26);
  assert.equal(pagedRes.prs.length, 501);
  assert.equal(pagedRes.prs[500].number, 501);
  assert.deepEqual(pagedRes.coverageWarnings, []);
}

console.log("ok - wave1 workflow unit tests passed");
