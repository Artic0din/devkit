import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const {
  workflow,
  step,
  ask,
  title,
  tags,
  skip,
  start,
  runs,
  store,
  daily,
  Tick,
} = T3;

const CONFIG_FILE_NAME = "fleet-drift-issue-sweep.json";
const MAX_SEARCH_PAGES = 10;
const MAX_LABEL_PAGES = 10;

const DEFAULT_STATE_LABELS: readonly string[] = [
  "ready-for-agent",
  "ready-for-human",
  "needs-info",
  "wontfix",
];

const SWEEP_BLOCKER_RE =
  /\b(?:locked|could be secrets|nested repository|has submodules|can't read|cannot read|git status failed|permission)\b/i;

export interface DriftHostConfig {
  readonly key: string;
  readonly label: string;
  readonly sshAlias: string | null;
  readonly os: "darwin" | "linux";
  readonly diskFreeWarnGb: number;
  readonly diskDropWarnGb: number;
  readonly sqliteWarnMb: number;
}

export interface FleetDriftConfig {
  readonly owners: readonly string[];
  readonly lookbackDays: number;
  readonly stateLabels: readonly string[];
  readonly hosts: readonly DriftHostConfig[];
  readonly maxItemsPerGroup: number;
}

export interface RawIssue {
  readonly repository: string;
  readonly number: number;
  readonly title: string;
  readonly url: string;
  readonly updatedAt: string;
  readonly labels: readonly string[];
  readonly labelsTruncated?: boolean;
}

export interface FetchIssuesResult {
  readonly issues: readonly RawIssue[];
  readonly coverageWarnings: readonly string[];
}

export interface IssueSummary {
  readonly scannedCount: number;
  readonly untriaged: readonly {
    readonly repository: string;
    readonly number: number;
    readonly title: string;
    readonly url: string;
  }[];
  readonly readyForAgentByRepo: Readonly<Record<string, number>>;
  readonly coverageWarnings: readonly string[];
}

export interface HostProbe {
  readonly key: string;
  readonly label: string;
  readonly reachable: boolean;
  readonly error: string | null;
  readonly diskFreeGb: number | null;
  readonly sqliteMb: number | null;
  readonly configBranch: string | null;
  readonly configDirtyCount: number;
  readonly sweepBlockedCount: number;
  readonly sweepTotalCount: number;
  readonly sweepError?: string | null;
  readonly fleetSyncActive: boolean | null;
  readonly fleetSyncError?: string | null;
  readonly t3ServiceHealthy: boolean | null;
  readonly t3CliVersion: string | null;
  readonly t3ServiceVersion: string | null;
}

export interface HostEvaluation {
  readonly key: string;
  readonly label: string;
  readonly diskFreeGb: number | null;
  readonly alerts: readonly string[];
}

const DriftInputSchema = Schema.Struct({
  forceReport: Schema.optional(Schema.Boolean),
  skipAsk: Schema.optional(Schema.Boolean),
});

const CheckpointedDriftConfigSchema = Schema.Struct({
  maxItemsPerGroup: Schema.Number,
});

const UntriagedIssueSchema = Schema.Struct({
  repository: Schema.String,
  number: Schema.Number,
  title: Schema.String,
  url: Schema.String,
});

const IssueSummarySchema = Schema.Struct({
  scannedCount: Schema.Number,
  untriaged: Schema.Array(UntriagedIssueSchema),
  readyForAgentByRepo: Schema.Record(Schema.String, Schema.Number),
  coverageWarnings: Schema.Array(Schema.String),
});

const HostEvalSchema = Schema.Struct({
  key: Schema.String,
  label: Schema.String,
  diskFreeGb: Schema.NullOr(Schema.Number),
  alerts: Schema.Array(Schema.String),
});

const DriftSnapshotSchema = Schema.Struct({
  fingerprint: Schema.NullOr(Schema.String),
  recordedAt: Schema.String,
  diskByHost: Schema.Record(Schema.String, Schema.Number),
});

const PriorStateSchema = Schema.Struct({
  fingerprint: Schema.NullOr(Schema.String),
  diskByHost: Schema.Record(Schema.String, Schema.Number),
});

const lastDriftStateEntry = store.entry("fleet-drift-issue-sweep/last-state", DriftSnapshotSchema);

function expandHome(inputPath: string): string {
  if (inputPath === "~") return os.homedir();
  if (inputPath.startsWith("~/")) return path.join(os.homedir(), inputPath.slice(2));
  return inputPath;
}

function workflowsDir(): string {
  const envDir = process.env.T3CODE_WORKFLOWS?.trim();
  if (envDir) return expandHome(envDir);
  return path.join(os.homedir(), ".t3", "workflows");
}

function configPath(): string {
  return path.join(workflowsDir(), ".config", CONFIG_FILE_NAME);
}

export function parseDriftConfig(raw: unknown): FleetDriftConfig {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error("Invalid fleet-drift-issue-sweep config: expected JSON object");
  }
  const obj = raw as Record<string, unknown>;
  if (!Array.isArray(obj.owners) || obj.owners.length === 0) {
    throw new Error('Invalid fleet-drift-issue-sweep config: "owners" must be a non-empty array');
  }
  const owners = obj.owners.map((v) => {
    if (typeof v !== "string" || !v.trim()) {
      throw new Error('Invalid fleet-drift-issue-sweep config: "owners" entries must be strings');
    }
    return v.trim();
  });

  const lookbackDays =
    typeof obj.lookbackDays === "number" &&
    Number.isInteger(obj.lookbackDays) &&
    obj.lookbackDays >= 1
      ? obj.lookbackDays
      : 14;

  const stateLabels =
    Array.isArray(obj.stateLabels) && obj.stateLabels.length > 0
      ? obj.stateLabels.map((v) => String(v).trim()).filter(Boolean)
      : [...DEFAULT_STATE_LABELS];

  const maxItemsPerGroup =
    typeof obj.maxItemsPerGroup === "number" &&
    Number.isInteger(obj.maxItemsPerGroup) &&
    obj.maxItemsPerGroup >= 1 &&
    obj.maxItemsPerGroup <= 25
      ? obj.maxItemsPerGroup
      : 5;

  if (!Array.isArray(obj.hosts) || obj.hosts.length === 0) {
    throw new Error('Invalid fleet-drift-issue-sweep config: "hosts" must be a non-empty array');
  }
  const hosts: DriftHostConfig[] = [];
  const seenKeys = new Set<string>();
  for (const [idx, entry] of obj.hosts.entries()) {
    if (!entry || typeof entry !== "object" || Array.isArray(entry)) {
      throw new Error(`Invalid fleet-drift-issue-sweep config: hosts[${idx}] must be an object`);
    }
    const h = entry as Record<string, unknown>;
    const key = typeof h.key === "string" ? h.key.trim() : "";
    const label = typeof h.label === "string" ? h.label.trim() : key;
    if (!key || seenKeys.has(key)) {
      throw new Error(`Invalid fleet-drift-issue-sweep config: hosts[${idx}].key invalid/duplicate`);
    }
    seenKeys.add(key);
    const sshAlias =
      h.sshAlias === null || h.sshAlias === undefined || h.sshAlias === "local"
        ? null
        : typeof h.sshAlias === "string" && h.sshAlias.trim()
          ? h.sshAlias.trim()
          : null;
    if (sshAlias && !/^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(sshAlias)) {
      throw new Error(
        `Invalid fleet-drift-issue-sweep config: hosts[${idx}].sshAlias must start with an alphanumeric character and contain only [A-Za-z0-9._-]`
      );
    }
    const hostOs = h.os === "darwin" || h.os === "linux" ? h.os : "linux";
    const diskFreeWarnGb =
      typeof h.diskFreeWarnGb === "number" && h.diskFreeWarnGb > 0 ? h.diskFreeWarnGb : 15;
    const diskDropWarnGb =
      typeof h.diskDropWarnGb === "number" && h.diskDropWarnGb > 0 ? h.diskDropWarnGb : 20;
    const sqliteWarnMb =
      typeof h.sqliteWarnMb === "number" && h.sqliteWarnMb > 0 ? h.sqliteWarnMb : 2048;

    hosts.push({
      key,
      label,
      sshAlias,
      os: hostOs,
      diskFreeWarnGb,
      diskDropWarnGb,
      sqliteWarnMb,
    });
  }

  return { owners, lookbackDays, stateLabels, hosts, maxItemsPerGroup };
}

function loadConfigOptional(): FleetDriftConfig | null {
  const file = configPath();
  if (!fs.existsSync(file)) return null;
  const raw = JSON.parse(fs.readFileSync(file, "utf8")) as unknown;
  return parseDriftConfig(raw);
}

function requireConfig(): FleetDriftConfig {
  const cfg = loadConfigOptional();
  if (!cfg) {
    throw new Error(
      `fleet-drift-issue-sweep is not configured: create ${configPath()} (see docs/t3-workflows.md)`
    );
  }
  return cfg;
}

function findBin(candidates: readonly string[], fallback: string): string {
  for (const bin of candidates) {
    if (fs.existsSync(bin)) return bin;
  }
  return fallback;
}

const GH_BIN = findBin(["/opt/homebrew/bin/gh", "/usr/bin/gh", "/usr/local/bin/gh"], "gh");
const SSH_BIN = findBin(["/usr/bin/ssh", "/opt/homebrew/bin/ssh"], "ssh");
const PYTHON_BIN = findBin(["/usr/bin/python3", "/opt/homebrew/bin/python3"], "python3");

const ISSUE_SEARCH_QUERY = `
query($searchQuery: String!, $cursor: String) {
  search(query: $searchQuery, type: ISSUE, first: 100, after: $cursor) {
    issueCount
    pageInfo {
      hasNextPage
      endCursor
    }
    nodes {
      ... on Issue {
        number
        title
        url
        updatedAt
        repository {
          nameWithOwner
        }
        labels(first: 100) {
          pageInfo {
            hasNextPage
            endCursor
          }
          nodes {
            name
          }
        }
      }
    }
  }
}
`;

const ISSUE_LABELS_PAGE_QUERY = `
query($owner: String!, $name: String!, $number: Int!, $cursor: String!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      labels(first: 100, after: $cursor) {
        pageInfo {
          hasNextPage
          endCursor
        }
        nodes {
          name
        }
      }
    }
  }
}
`;

export type GhRunner = (args: readonly string[]) => string;

function runGh(args: readonly string[]): string {
  return execFileSync(GH_BIN, [...args], {
    encoding: "utf8",
    timeout: 60_000,
    maxBuffer: 20 * 1024 * 1024,
  });
}

function fetchRemainingLabels(
  repo: string,
  issueNumber: number,
  initialCursor: string,
  ghRunner: GhRunner
): { labels: string[]; truncated: boolean } {
  const [owner, name] = repo.split("/");
  if (!owner || !name) return { labels: [], truncated: true };
  let cursor: string | null = initialCursor;
  const labels: string[] = [];

  for (let page = 0; page < MAX_LABEL_PAGES && cursor; page += 1) {
    const raw = JSON.parse(
      ghRunner([
        "api",
        "graphql",
        "-f",
        `query=${ISSUE_LABELS_PAGE_QUERY}`,
        "-f",
        `owner=${owner}`,
        "-f",
        `name=${name}`,
        "-F",
        `number=${issueNumber}`,
        "-f",
        `cursor=${cursor}`,
      ])
    ) as {
      data?: {
        repository?: {
          issue?: {
            labels?: {
              pageInfo?: { hasNextPage?: boolean; endCursor?: string | null };
              nodes?: Array<{ name?: string }>;
            };
          };
        };
      };
    };
    const conn = raw.data?.repository?.issue?.labels;
    if (!conn || !Array.isArray(conn.nodes)) {
      return { labels, truncated: true };
    }
    for (const l of conn.nodes) {
      const val = String(l?.name ?? "").trim();
      if (val) labels.push(val);
    }
    if (!conn.pageInfo?.hasNextPage) {
      return { labels, truncated: false };
    }
    cursor = conn.pageInfo.endCursor ?? null;
  }
  return { labels, truncated: true };
}

function localCutoffDate(lookbackDays: number, now: Date = new Date()): string {
  const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - lookbackDays);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export function fetchOpenIssues(
  owners: readonly string[],
  lookbackDays: number,
  ghRunner: GhRunner = runGh
): FetchIssuesResult {
  const cutoff = localCutoffDate(lookbackDays);
  const seen = new Set<string>();
  const issues: RawIssue[] = [];
  const coverageWarnings: string[] = [];

  for (const owner of owners) {
    const searchQuery = `is:issue is:open archived:false user:${owner} updated:>=${cutoff}`;
    let cursor: string | null = null;
    let ownerSeen = 0;
    let reportedCount: number | null = null;
    let searchHasMore = false;

    for (let page = 0; page < MAX_SEARCH_PAGES; page += 1) {
      const args = [
        "api",
        "graphql",
        "-f",
        `query=${ISSUE_SEARCH_QUERY}`,
        "-f",
        `searchQuery=${searchQuery}`,
      ];
      if (cursor) args.push("-f", `cursor=${cursor}`);
      const raw = JSON.parse(ghRunner(args)) as {
        data?: {
          search?: {
            issueCount?: number;
            pageInfo?: { hasNextPage?: boolean; endCursor?: string | null };
            nodes?: Array<Record<string, unknown>>;
          };
        };
      };
      const search = raw.data?.search;
      if (typeof search?.issueCount === "number") {
        reportedCount = search.issueCount;
      }
      for (const node of search?.nodes ?? []) {
        if (!node || typeof node.url !== "string" || seen.has(node.url)) continue;
        seen.add(node.url);
        ownerSeen += 1;

        const repoObj = node.repository as { nameWithOwner?: string } | undefined;
        const repoName = String(repoObj?.nameWithOwner ?? "");
        const issueNumber = Number(node.number ?? 0);
        const labelsConn = node.labels as
          | {
              pageInfo?: { hasNextPage?: boolean; endCursor?: string | null };
              nodes?: Array<{ name?: string }>;
            }
          | undefined;
        const labels = (labelsConn?.nodes ?? [])
          .map((l) => String(l?.name ?? "").trim())
          .filter(Boolean);
        let labelsTruncated = false;

        if (labelsConn?.pageInfo?.hasNextPage) {
          if (labelsConn.pageInfo.endCursor) {
            const extra = fetchRemainingLabels(
              repoName,
              issueNumber,
              labelsConn.pageInfo.endCursor,
              ghRunner
            );
            labels.push(...extra.labels);
            labelsTruncated = extra.truncated;
          } else {
            labelsTruncated = true;
          }
          if (labelsTruncated) {
            coverageWarnings.push(`${repoName}#${issueNumber}: labels truncated`);
          }
        }

        issues.push({
          repository: repoName,
          number: issueNumber,
          title: String(node.title ?? ""),
          url: node.url,
          updatedAt: String(node.updatedAt ?? ""),
          labels,
          labelsTruncated,
        });
      }

      searchHasMore = Boolean(search?.pageInfo?.hasNextPage);
      if (!searchHasMore || !search?.pageInfo?.endCursor) break;
      cursor = search.pageInfo.endCursor;
    }

    if (searchHasMore || (reportedCount !== null && reportedCount > ownerSeen)) {
      coverageWarnings.push(
        `Issue search for owner "${owner}" truncated (fetched ${ownerSeen} of ${reportedCount ?? "more"})`
      );
    }
  }
  return { issues, coverageWarnings };
}

export function classifyIssues(
  issues: readonly RawIssue[],
  stateLabels: readonly string[],
  coverageWarnings: readonly string[] = []
): IssueSummary {
  const stateSet = new Set(stateLabels.map((l) => l.toLowerCase()));
  const untriaged: Array<{
    repository: string;
    number: number;
    title: string;
    url: string;
  }> = [];
  const readyForAgentByRepo: Record<string, number> = {};

  const sorted = issues.slice().sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
  for (const issue of sorted) {
    const lowerLabels = new Set(issue.labels.map((l) => l.toLowerCase()));
    if (lowerLabels.has("ready-for-agent")) {
      readyForAgentByRepo[issue.repository] = (readyForAgentByRepo[issue.repository] ?? 0) + 1;
    }
    const hasState = [...lowerLabels].some((l) => stateSet.has(l));
    if (!hasState || lowerLabels.has("needs-triage")) {
      untriaged.push({
        repository: issue.repository,
        number: issue.number,
        title: issue.title,
        url: issue.url,
      });
    }
  }

  return {
    scannedCount: sorted.length,
    untriaged,
    readyForAgentByRepo,
    coverageWarnings: [...coverageWarnings],
  };
}

export function normalizeT3Version(raw: string | null | undefined): string | null {
  if (!raw || typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const stripped = trimmed.replace(/^t3\s+/i, "").replace(/^v(?=\d)/i, "").trim();
  return stripped || null;
}

export function parseAgentSweepOutput(text: string): {
  blockedCount: number;
  totalCount: number;
} {
  let blockedCount = 0;
  let totalCount = 0;
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    const parts = rawLine.split("\t");
    if (parts.length < 4) continue;
    const kind = parts[0]?.trim().toLowerCase() ?? "";
    const action = parts[1]?.trim().toLowerCase() ?? "";
    const reason = parts.slice(4).join("\t").trim();
    if (!kind || kind === "summary") continue;
    totalCount += 1;
    if (action === "error" || action === "warning" || action === "blocked") {
      blockedCount += 1;
    } else if (action === "keep" && SWEEP_BLOCKER_RE.test(reason)) {
      blockedCount += 1;
    }
  }
  return { blockedCount, totalCount };
}

const HOST_PROBE_PY = `
import json, os, pathlib, re, shutil, subprocess, sys

home = pathlib.Path.home()
out = {
    "diskFreeGb": None,
    "sqliteMb": None,
    "configBranch": None,
    "configDirtyCount": 0,
    "sweepBlockedCount": 0,
    "sweepTotalCount": 0,
    "sweepError": None,
    "fleetSyncActive": None,
    "fleetSyncError": None,
    "t3ServiceHealthy": None,
    "t3CliVersion": None,
    "t3ServiceVersion": None,
}

def norm_version(raw):
    if not isinstance(raw, str):
        return None
    s = re.sub(r"^t3\\s+", "", raw.strip(), flags=re.I)
    s = re.sub(r"^v(?=\\d)", "", s, flags=re.I).strip()
    return s or None

try:
    usage = shutil.disk_usage(str(home))
    out["diskFreeGb"] = round(usage.free / (1024 ** 3), 2)
except OSError:
    pass

db = home / ".t3" / "userdata" / "statev2.sqlite"
if db.is_file():
    try:
        out["sqliteMb"] = round(db.stat().st_size / (1024 ** 2), 1)
    except OSError:
        pass

cfg_repo = home / "Metisary" / "Enviroment" / "config"
if (cfg_repo / ".git").exists():
    try:
        br = subprocess.run(["git", "-C", str(cfg_repo), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=10)
        if br.returncode == 0:
            out["configBranch"] = br.stdout.strip()
        st = subprocess.run(["git", "-C", str(cfg_repo), "status", "--porcelain"], capture_output=True, text=True, timeout=10)
        if st.returncode == 0:
            out["configDirtyCount"] = sum(1 for line in st.stdout.splitlines() if line.strip())
    except Exception:
        pass

sweep = cfg_repo / "scripts" / "agent-sweep"
blocker_re = re.compile(r"\\b(?:locked|could be secrets|nested repository|has submodules|can't read|cannot read|git status failed|permission)\\b", re.I)
if sweep.is_file():
    try:
        res = subprocess.run([sys.executable, str(sweep), "--no-fetch"], capture_output=True, text=True, timeout=30)
        blocked = 0
        total = 0
        for line in res.stdout.splitlines():
            parts = line.split("\\t")
            if len(parts) < 4:
                continue
            kind = parts[0].strip().lower()
            action = parts[1].strip().lower()
            reason = "\\t".join(parts[4:]).strip()
            if not kind or kind == "summary":
                continue
            total += 1
            if action in ("error", "warning", "blocked") or (action == "keep" and blocker_re.search(reason)):
                blocked += 1
        out["sweepBlockedCount"] = blocked
        out["sweepTotalCount"] = total
        if res.returncode != 0:
            err_msg = (res.stderr or res.stdout).strip().splitlines()[:1]
            out["sweepError"] = f"exit {res.returncode}: {err_msg[0]}" if err_msg else f"exit {res.returncode}"
    except Exception as exc:
        out["sweepError"] = str(exc)[:180]

rt = home / ".t3" / "userdata" / "server-runtime.json"
rt_data = None
rt_pid_alive = False
if rt.is_file():
    try:
        rt_data = json.loads(rt.read_text(encoding="utf-8"))
        pid = rt_data.get("pid")
        if isinstance(pid, int) and pid > 0:
            os.kill(pid, 0)
            rt_pid_alive = True
    except Exception:
        rt_pid_alive = False

if sys.platform == "linux":
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", "fleet-sync.timer"], capture_output=True, text=True, timeout=10)
        out["fleetSyncActive"] = r.returncode == 0 and r.stdout.strip() == "active"
        if r.returncode != 0 and "inactive" not in r.stdout.strip() and r.stderr.strip():
            out["fleetSyncError"] = r.stderr.strip().splitlines()[0][:160]
    except Exception as exc:
        out["fleetSyncActive"] = False
        out["fleetSyncError"] = str(exc)[:160]
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", "t3code.service"], capture_output=True, text=True, timeout=10)
        out["t3ServiceHealthy"] = (r.returncode == 0 and r.stdout.strip() == "active") or rt_pid_alive
    except Exception:
        out["t3ServiceHealthy"] = rt_pid_alive
else:
    try:
        r = subprocess.run(["launchctl", "list"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0:
            out["fleetSyncActive"] = "com.metisary.fleet-sync" in r.stdout
            out["t3ServiceHealthy"] = ("com.t3tools.t3code.service" in r.stdout) or rt_pid_alive
        else:
            out["fleetSyncActive"] = False
            out["fleetSyncError"] = f"launchctl exit {r.returncode}"
            out["t3ServiceHealthy"] = rt_pid_alive
    except Exception as exc:
        out["fleetSyncActive"] = False
        out["fleetSyncError"] = str(exc)[:160]
        out["t3ServiceHealthy"] = rt_pid_alive

if rt_pid_alive and isinstance(rt_data, dict):
    out["t3ServiceVersion"] = norm_version(rt_data.get("serverVersion"))

env_path = os.environ.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin:" + str(home / ".local/bin")
env = {**os.environ, "PATH": env_path}
t3_bin = shutil.which("t3", path=env_path)
if t3_bin:
    try:
        v = subprocess.run([t3_bin, "--version"], capture_output=True, text=True, timeout=10, env=env)
        if v.returncode == 0 and v.stdout.strip():
            out["t3CliVersion"] = norm_version(v.stdout.strip().splitlines()[-1])
    except Exception:
        pass

print(json.dumps(out))
`;

function probeHost(host: DriftHostConfig): HostProbe {
  try {
    let rawOut: string;
    if (host.sshAlias === null) {
      rawOut = execFileSync(PYTHON_BIN, ["-c", HOST_PROBE_PY], {
        encoding: "utf8",
        timeout: 45_000,
      });
    } else {
      rawOut = execFileSync(
        SSH_BIN,
        ["-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "--", host.sshAlias, "python3 -"],
        {
          input: HOST_PROBE_PY,
          encoding: "utf8",
          timeout: 45_000,
        }
      );
    }
    const parsed = JSON.parse(rawOut.trim()) as Partial<HostProbe>;
    return {
      key: host.key,
      label: host.label,
      reachable: true,
      error: null,
      diskFreeGb: typeof parsed.diskFreeGb === "number" ? parsed.diskFreeGb : null,
      sqliteMb: typeof parsed.sqliteMb === "number" ? parsed.sqliteMb : null,
      configBranch: typeof parsed.configBranch === "string" ? parsed.configBranch : null,
      configDirtyCount: typeof parsed.configDirtyCount === "number" ? parsed.configDirtyCount : 0,
      sweepBlockedCount: typeof parsed.sweepBlockedCount === "number" ? parsed.sweepBlockedCount : 0,
      sweepTotalCount: typeof parsed.sweepTotalCount === "number" ? parsed.sweepTotalCount : 0,
      sweepError: typeof parsed.sweepError === "string" && parsed.sweepError ? parsed.sweepError : null,
      fleetSyncActive:
        typeof parsed.fleetSyncActive === "boolean" ? parsed.fleetSyncActive : null,
      fleetSyncError:
        typeof parsed.fleetSyncError === "string" && parsed.fleetSyncError
          ? parsed.fleetSyncError
          : null,
      t3ServiceHealthy:
        typeof parsed.t3ServiceHealthy === "boolean" ? parsed.t3ServiceHealthy : null,
      t3CliVersion: normalizeT3Version(
        typeof parsed.t3CliVersion === "string" ? parsed.t3CliVersion : null
      ),
      t3ServiceVersion: normalizeT3Version(
        typeof parsed.t3ServiceVersion === "string" ? parsed.t3ServiceVersion : null
      ),
    };
  } catch (err) {
    return {
      key: host.key,
      label: host.label,
      reachable: false,
      error: String(err instanceof Error ? err.message : err).slice(0, 200),
      diskFreeGb: null,
      sqliteMb: null,
      configBranch: null,
      configDirtyCount: 0,
      sweepBlockedCount: 0,
      sweepTotalCount: 0,
      fleetSyncActive: null,
      t3ServiceHealthy: null,
      t3CliVersion: null,
      t3ServiceVersion: null,
    };
  }
}

export function evaluateHostHealth(
  probe: HostProbe,
  prevDiskGb: number | null,
  hostCfg: DriftHostConfig
): HostEvaluation {
  const alerts: string[] = [];

  if (!probe.reachable) {
    alerts.push(`Host unreachable (${probe.error ?? "ssh/probe failed"})`);
    return { key: probe.key, label: probe.label, diskFreeGb: null, alerts };
  }

  if (probe.diskFreeGb !== null && probe.diskFreeGb < hostCfg.diskFreeWarnGb) {
    alerts.push(`Low free disk: ${probe.diskFreeGb} GB (< ${hostCfg.diskFreeWarnGb} GB threshold)`);
  }
  if (
    probe.diskFreeGb !== null &&
    prevDiskGb !== null &&
    prevDiskGb - probe.diskFreeGb >= hostCfg.diskDropWarnGb
  ) {
    const drop = Math.round((prevDiskGb - probe.diskFreeGb) * 10) / 10;
    alerts.push(
      `Sudden disk drop: -${drop} GB since last sweep (${prevDiskGb} -> ${probe.diskFreeGb} GB)`
    );
  }
  if (probe.sqliteMb !== null && probe.sqliteMb >= hostCfg.sqliteWarnMb) {
    alerts.push(`T3 statev2.sqlite bloated: ${probe.sqliteMb} MB (>= ${hostCfg.sqliteWarnMb} MB)`);
  }
  if (probe.configBranch !== null && probe.configBranch !== "main") {
    alerts.push(`~/Metisary/Enviroment/config off main (branch: ${probe.configBranch})`);
  }
  if (probe.configDirtyCount > 0) {
    alerts.push(`~/Metisary/Enviroment/config dirty (${probe.configDirtyCount} file(s))`);
  }
  if (probe.sweepError) {
    alerts.push(`agent-sweep failed: ${probe.sweepError}`);
  }
  if (probe.sweepBlockedCount > 0) {
    alerts.push(`agent-sweep reports ${probe.sweepBlockedCount} blocked leftover(s)`);
  }
  if (probe.fleetSyncActive === false || probe.fleetSyncError) {
    alerts.push(
      probe.fleetSyncError
        ? `fleet-sync scheduler unavailable (${probe.fleetSyncError})`
        : "fleet-sync scheduler is not active"
    );
  } else if (probe.fleetSyncActive === null) {
    alerts.push("fleet-sync scheduler status could not be verified");
  }
  if (probe.t3ServiceHealthy === false) {
    alerts.push("T3 Code service is not running");
  } else if (probe.t3ServiceHealthy === null) {
    alerts.push("T3 Code service health could not be verified");
  }
  const cliVer = normalizeT3Version(probe.t3CliVersion);
  const svcVer = normalizeT3Version(probe.t3ServiceVersion);
  if (cliVer && svcVer && cliVer !== svcVer) {
    alerts.push(`T3 CLI (${cliVer}) != service (${svcVer})`);
  }

  return {
    key: probe.key,
    label: probe.label,
    diskFreeGb: probe.diskFreeGb,
    alerts,
  };
}

export function computeDriftFingerprint(
  issues: IssueSummary,
  hosts: readonly HostEvaluation[]
): string {
  const canonical = {
    untriaged: issues.untriaged.map((i) => i.url).sort(),
    readyForAgentByRepo: Object.entries(issues.readyForAgentByRepo).sort((a, b) =>
      a[0].localeCompare(b[0])
    ),
    coverageWarnings: [...issues.coverageWarnings].sort(),
    hosts: hosts
      .map((h) => ({
        key: h.key,
        alerts: [...h.alerts].sort(),
      }))
      .sort((a, b) => a.key.localeCompare(b.key)),
  };
  return crypto.createHash("sha256").update(JSON.stringify(canonical)).digest("hex");
}

export function formatDriftMarkdown(
  issues: IssueSummary,
  hosts: readonly HostEvaluation[],
  maxPerGroup: number
): string {
  const lines: string[] = [];
  const totalAlerts = hosts.reduce((acc, h) => acc + h.alerts.length, 0);

  lines.push(
    `Fleet Drift & Issue Sweep: ${issues.untriaged.length} untriaged issue(s), ${totalAlerts} host alert(s) across ${hosts.length} host(s)`
  );

  if (issues.coverageWarnings.length > 0) {
    lines.push("\n### Coverage Warnings");
    for (const w of issues.coverageWarnings.slice(0, maxPerGroup)) {
      lines.push(`- ${w}`);
    }
  }

  const alertedHosts = hosts.filter((h) => h.alerts.length > 0);
  if (alertedHosts.length > 0) {
    lines.push("\n### Fleet Host Alerts");
    for (const h of alertedHosts.slice(0, maxPerGroup)) {
      lines.push(`- **${h.label}** (${h.diskFreeGb ?? "?"} GB free): ${h.alerts.join("; ")}`);
    }
  }

  if (issues.untriaged.length > 0) {
    lines.push(`\n### Untriaged Issues (${issues.untriaged.length})`);
    for (const i of issues.untriaged.slice(0, maxPerGroup)) {
      lines.push(`- ${i.repository}#${i.number}: ${i.title} (${i.url})`);
    }
    if (issues.untriaged.length > maxPerGroup) {
      lines.push(`- ...and ${issues.untriaged.length - maxPerGroup} more`);
    }
  }

  const readyEntries = Object.entries(issues.readyForAgentByRepo).sort((a, b) => b[1] - a[1]);
  if (readyEntries.length > 0) {
    lines.push("\n### Ready-for-Agent Queue");
    for (const [repo, count] of readyEntries.slice(0, maxPerGroup)) {
      lines.push(`- ${repo}: ${count}`);
    }
  }

  return lines.join("\n");
}

function localDateString(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

const fleetDriftIssueSweepWorkflow = workflow(
  "fleet-drift-issue-sweep",
  {
    version: 1,
    payload: DriftInputSchema,
    asks: { driftDigest: "Review fleet drift and issue queue" },
    concurrency: 1,
  },
  Effect.fn(function* (input) {
    yield* tags(["fleet", "drift", "issues", "sweep"]);

    const runCfg = yield* step(
      "load-config",
      { returns: CheckpointedDriftConfigSchema },
      Effect.sync(() => {
        const loaded = requireConfig();
        return { maxItemsPerGroup: loaded.maxItemsPerGroup };
      })
    );

    const priorState = yield* step(
      "read-last-state",
      { returns: PriorStateSchema },
      Effect.gen(function* () {
        const prevOpt = yield* lastDriftStateEntry.get;
        return Option.isNone(prevOpt)
          ? { fingerprint: null, diskByHost: {} }
          : {
              fingerprint: prevOpt.value.fingerprint,
              diskByHost: { ...prevOpt.value.diskByHost },
            };
      })
    );

    const prevDiskByHost: Record<string, number> = { ...priorState.diskByHost };
    const prevFingerprint = priorState.fingerprint;

    const issueSummary = yield* step(
      "scan-open-issues",
      {
        returns: IssueSummarySchema,
        retry: { times: 2, schedule: Schedule.exponential("5 seconds") },
      },
      Effect.sync(() => {
        const cfg = requireConfig();
        const fetched = fetchOpenIssues(cfg.owners, cfg.lookbackDays);
        return classifyIssues(fetched.issues, cfg.stateLabels, fetched.coverageWarnings);
      })
    );

    const hostEvals = yield* step(
      "probe-fleet-hosts",
      { returns: Schema.Array(HostEvalSchema) },
      Effect.sync(() => {
        const cfg = requireConfig();
        return cfg.hosts.map((h) => {
          const probe = probeHost(h);
          const prevDisk = typeof prevDiskByHost[h.key] === "number" ? prevDiskByHost[h.key] : null;
          return evaluateHostHealth(probe, prevDisk, h);
        });
      })
    );

    const nextDiskByHost: Record<string, number> = { ...prevDiskByHost };
    for (const h of hostEvals) {
      if (h.diskFreeGb !== null) {
        nextDiskByHost[h.key] = h.diskFreeGb;
      }
    }

    const fingerprint = computeDriftFingerprint(issueSummary, hostEvals);
    const totalAlerts = hostEvals.reduce((acc, h) => acc + h.alerts.length, 0);
    const totalReadyForAgent = Object.values(issueSummary.readyForAgentByRepo).reduce(
      (acc, count) => acc + count,
      0
    );

    if (!input.forceReport) {
      if (prevFingerprint === fingerprint) {
        yield* step(
          "save-disk-baseline",
          { returns: Schema.Void },
          lastDriftStateEntry.set({
            fingerprint,
            recordedAt: new Date().toISOString(),
            diskByHost: nextDiskByHost,
          })
        );
        return yield* skip("no new fleet drift or untriaged issue changes since last sweep");
      }
      if (
        issueSummary.untriaged.length === 0 &&
        issueSummary.coverageWarnings.length === 0 &&
        totalAlerts === 0 &&
        totalReadyForAgent === 0 &&
        prevFingerprint === null
      ) {
        yield* step(
          "save-state",
          { returns: Schema.Void },
          lastDriftStateEntry.set({
            fingerprint,
            recordedAt: new Date().toISOString(),
            diskByHost: nextDiskByHost,
          })
        );
        return yield* skip(`fleet healthy across ${hostEvals.length} host(s), 0 untriaged issues`);
      }
    }

    const summary = formatDriftMarkdown(issueSummary, hostEvals, runCfg.maxItemsPerGroup);
    yield* title(
      `Fleet Drift: ${totalAlerts} host alert(s), ${issueSummary.untriaged.length} untriaged, ${totalReadyForAgent} ready-for-agent`
    );

    if (input.skipAsk) {
      yield* step(
        "save-state",
        { returns: Schema.Void },
        lastDriftStateEntry.set({
          fingerprint,
          recordedAt: new Date().toISOString(),
          diskByHost: nextDiskByHost,
        })
      );
      return { fingerprint, summary, issueSummary, hostEvals };
    }

    const answer = yield* ask("review-drift", {
      kind: "driftDigest",
      title: `Fleet Drift & Issue Queue (${totalAlerts} alert(s), ${issueSummary.untriaged.length} untriaged, ${totalReadyForAgent} ready)`,
      choices: ["acknowledge"],
      timeout: "18 hours",
      data: { summary, issueSummary, hostEvals },
    });

    // Always persist the fresh per-host disk baseline; advance the digest fingerprint only when acknowledged.
    yield* step(
      "save-state",
      { returns: Schema.Void },
      lastDriftStateEntry.set({
        fingerprint: !Option.isNone(answer) ? fingerprint : prevFingerprint,
        recordedAt: new Date().toISOString(),
        diskByHost: nextDiskByHost,
      })
    );

    return { fingerprint, summary, issueSummary, hostEvals };
  })
);

const dailyFleetDriftIssueSweepWorkflow = workflow(
  "fleet-drift-issue-sweep-daily",
  {
    version: 1,
    payload: Tick,
    triggers: [daily("08:00")],
    concurrency: 1,
  },
  Effect.fn(function* (tick, run) {
    const localDay = localDateString(new Date(tick.scheduledAt));
    yield* title(`Fleet drift check ${localDay}`);
    yield* tags(["fleet", "drift", "daily"]);

    const configured = yield* step(
      "check-config",
      { returns: Schema.Boolean },
      Effect.sync(() => loadConfigOptional() !== null)
    );
    if (!configured) {
      return yield* skip(`not configured (missing ${configPath()})`);
    }

    const started = yield* step(
      "start-drift-sweep",
      { returns: Schema.Struct({ runId: Schema.String, reused: Schema.Boolean }) },
      Effect.gen(function* () {
        const dayPrefix = `fleet-drift-issue-sweep/${localDay}/`;
        const existing = yield* runs({
          workflow: fleetDriftIssueSweepWorkflow,
          keyPrefix: dayPrefix,
        });
        const active = existing.find(
          (r) => r.status === "running" || r.status === "waiting" || r.status === "paused"
        );
        if (active) {
          return { runId: active.id, reused: true };
        }
        const child = yield* start(
          fleetDriftIssueSweepWorkflow,
          { forceReport: false, skipAsk: false },
          { key: `${dayPrefix}${run.id}` }
        );
        return { runId: child.runId, reused: false };
      })
    );
    return started;
  })
);

export { fleetDriftIssueSweepWorkflow, dailyFleetDriftIssueSweepWorkflow };
export default fleetDriftIssueSweepWorkflow;
