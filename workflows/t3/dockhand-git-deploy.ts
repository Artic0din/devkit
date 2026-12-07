import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import zlib from "node:zlib";

const {
  workflow,
  step,
  ask,
  sleep,
  title,
  tags,
  stop,
  skip,
  start,
  runs,
  within,
  store,
  every,
  Tick,
} = T3;

const MAX_BATCH_B64_BYTES = 40_000;
const MAX_CHUNK_RAW_BYTES = 24_000;
const MAX_IDLE_WAIT_ATTEMPTS = 36;
const STARTUP_LOG_WAIT_ATTEMPTS = 20;
const START_ATTEMPTS = 3;

interface ServiceImportProbeConfig {
  module: string;
  className: string;
  loadMethod: string;
  expectedPathTemplate: string;
  fallbackTag?: string;
}

interface ApiProbeConfig {
  configYamlPath: string;
  secretYamlPath: readonly string[];
  secretHeader: string;
  healthUrl: string;
  jobsUrl?: string;
  dashboardKeyYamlPath?: readonly string[];
  dashboardStatusUrl?: string;
  servicesUrl?: string;
  serviceImport?: ServiceImportProbeConfig;
}

interface DockhandDeployConfig {
  label: string;
  repoPath: string;
  remote: string;
  branch: string;
  dockhandBaseUrl: string;
  dockhandEnvId: string;
  keychainService: string | null;
  keychainAccount: string | null;
  tokenFile: string | null;
  tokenEnv: string | null;
  targetContainer: string;
  dockhandContainer: string;
  remoteTargetDir: string;
  remotePython: string;
  stampFile: string;
  loadedLogPattern: string | null;
  apiProbe: ApiProbeConfig | null;
}

const DeployInputSchema = Schema.Struct({
  targetSha: Schema.optional(Schema.String),
  skipApproval: Schema.optional(Schema.Boolean),
  force: Schema.optional(Schema.Boolean),
});

const PlanSchema = Schema.Struct({
  label: Schema.String,
  targetContainer: Schema.String,
  configFingerprint: Schema.String,
  targetSha: Schema.String,
  shortTargetSha: Schema.String,
  deployedSha: Schema.NullOr(Schema.String),
  totalExpectedFiles: Schema.Number,
  toUpload: Schema.Array(Schema.String),
  toDelete: Schema.Array(Schema.String),
  changedServices: Schema.Array(Schema.String),
  commits: Schema.Array(Schema.String),
});

const RevalidateSchema = Schema.Struct({
  valid: Schema.Boolean,
  reason: Schema.String,
});

const PollCheckSchema = Schema.Struct({
  configured: Schema.Boolean,
  label: Schema.String,
  targetContainer: Schema.String,
  targetSha: Schema.String,
  deployedSha: Schema.NullOr(Schema.String),
  skippedSha: Schema.NullOr(Schema.String),
  driftCount: Schema.Number,
  needsDeploy: Schema.Boolean,
  reason: Schema.String,
});

const IdleCheckSchema = Schema.Struct({
  idle: Schema.Boolean,
  activeItems: Schema.Array(Schema.String),
});

const SyncFilesResultSchema = Schema.Struct({
  abortedReason: Schema.NullOr(Schema.String),
  uploadedFiles: Schema.Number,
  deletedFiles: Schema.Number,
  batchesSent: Schema.Number,
});

const VerifyBlobsResultSchema = Schema.Struct({
  abortedReason: Schema.NullOr(Schema.String),
  expectedCount: Schema.Number,
  remoteCount: Schema.Number,
  matchedCount: Schema.Number,
});

const PreRestartStateSchema = Schema.Struct({
  startedAt: Schema.String,
  status: Schema.String,
  health: Schema.String,
  restartCount: Schema.Number,
});

const RestartResultSchema = Schema.Struct({
  abortedReason: Schema.NullOr(Schema.String),
  priorStartedAt: Schema.String,
  newStartedAt: Schema.String,
  status: Schema.String,
  health: Schema.String,
  restartCount: Schema.Number,
  reusedCompletedRestart: Schema.Boolean,
  loadedServicesLine: Schema.NullOr(Schema.String),
});

const LiveVerifyResultSchema = Schema.Struct({
  checkedApi: Schema.Boolean,
  healthStatus: Schema.NullOr(Schema.Number),
  apiServicesStatus: Schema.NullOr(Schema.Number),
  daemonServiceCount: Schema.Number,
  loadErrorCount: Schema.Number,
  registeredInDaemon: Schema.Array(Schema.String),
  verifiedServices: Schema.Array(
    Schema.Struct({
      tag: Schema.String,
      sourceFile: Schema.String,
    })
  ),
});

const StampResultSchema = Schema.Struct({
  abortedReason: Schema.NullOr(Schema.String),
  stampedSha: Schema.NullOr(Schema.String),
});

function workflowsRoot(): string {
  const configured = process.env.T3CODE_WORKFLOWS;
  if (configured && configured.trim() !== "") return expandHome(configured.trim());
  return path.join(os.homedir(), ".t3", "workflows");
}

function configPath(): string {
  return path.join(workflowsRoot(), ".config", "dockhand-git-deploy.json");
}

function expandHome(inputPath: string): string {
  if (inputPath === "~") return os.homedir();
  if (inputPath.startsWith("~/")) return path.join(os.homedir(), inputPath.slice(2));
  return inputPath;
}

function requireNonEmptyString(obj: Record<string, unknown>, key: string): string {
  const value = obj[key];
  if (typeof value !== "string" || value.trim() === "") {
    throw new Error(`Invalid dockhand-git-deploy config: missing non-empty string "${key}"`);
  }
  return value.trim();
}

function parseApiProbeConfig(raw: unknown): ApiProbeConfig | null {
  if (raw === undefined || raw === null) return null;
  if (typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error('Invalid dockhand-git-deploy config: "apiProbe" must be an object');
  }
  const obj = raw as Record<string, unknown>;
  const secretPathRaw = obj.secretYamlPath;
  if (
    !Array.isArray(secretPathRaw) ||
    secretPathRaw.length === 0 ||
    !secretPathRaw.every((v) => typeof v === "string" && v.trim() !== "")
  ) {
    throw new Error('Invalid dockhand-git-deploy config: "apiProbe.secretYamlPath" must be a non-empty string array');
  }

  let dashboardKeyYamlPath: string[] | undefined;
  if (obj.dashboardKeyYamlPath !== undefined && obj.dashboardKeyYamlPath !== null) {
    if (
      !Array.isArray(obj.dashboardKeyYamlPath) ||
      obj.dashboardKeyYamlPath.length === 0 ||
      !obj.dashboardKeyYamlPath.every((v) => typeof v === "string" && v.trim() !== "")
    ) {
      throw new Error(
        'Invalid dockhand-git-deploy config: "apiProbe.dashboardKeyYamlPath" must be a non-empty string array'
      );
    }
    dashboardKeyYamlPath = obj.dashboardKeyYamlPath.map((v) => (v as string).trim());
  }

  let serviceImport: ServiceImportProbeConfig | undefined;
  if (obj.serviceImport !== undefined && obj.serviceImport !== null) {
    if (typeof obj.serviceImport !== "object" || Array.isArray(obj.serviceImport)) {
      throw new Error('Invalid dockhand-git-deploy config: "apiProbe.serviceImport" must be an object');
    }
    const si = obj.serviceImport as Record<string, unknown>;
    serviceImport = {
      module: requireNonEmptyString(si, "module"),
      className: requireNonEmptyString(si, "className"),
      loadMethod: requireNonEmptyString(si, "loadMethod"),
      expectedPathTemplate: requireNonEmptyString(si, "expectedPathTemplate"),
      fallbackTag: typeof si.fallbackTag === "string" && si.fallbackTag.trim() ? si.fallbackTag.trim() : undefined,
    };
  }

  return {
    configYamlPath: requireNonEmptyString(obj, "configYamlPath"),
    secretYamlPath: secretPathRaw.map((v) => (v as string).trim()),
    secretHeader: requireNonEmptyString(obj, "secretHeader"),
    healthUrl: requireNonEmptyString(obj, "healthUrl"),
    jobsUrl: typeof obj.jobsUrl === "string" && obj.jobsUrl.trim() ? obj.jobsUrl.trim() : undefined,
    dashboardKeyYamlPath,
    dashboardStatusUrl:
      typeof obj.dashboardStatusUrl === "string" && obj.dashboardStatusUrl.trim()
        ? obj.dashboardStatusUrl.trim()
        : undefined,
    servicesUrl: typeof obj.servicesUrl === "string" && obj.servicesUrl.trim() ? obj.servicesUrl.trim() : undefined,
    serviceImport,
  };
}

function loadConfigOptional(): DockhandDeployConfig | null {
  const file = configPath();
  if (!fs.existsSync(file)) return null;
  const raw = JSON.parse(fs.readFileSync(file, "utf8")) as unknown;
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error(`Invalid JSON object in ${file}`);
  }
  const obj = raw as Record<string, unknown>;
  const targetContainer = requireNonEmptyString(obj, "targetContainer");
  const stampFile =
    typeof obj.stampFile === "string" && obj.stampFile.trim() ? obj.stampFile.trim() : ".deployed-sha";
  if (stampFile.includes("/") || stampFile === "." || stampFile === "..") {
    throw new Error(`Invalid stampFile "${stampFile}": must be a single filename`);
  }

  const keychainService =
    typeof obj.keychainService === "string" && obj.keychainService.trim()
      ? obj.keychainService.trim()
      : null;
  const keychainAccount =
    typeof obj.keychainAccount === "string" && obj.keychainAccount.trim()
      ? obj.keychainAccount.trim()
      : null;
  const tokenFile =
    typeof obj.tokenFile === "string" && obj.tokenFile.trim()
      ? expandHome(obj.tokenFile.trim())
      : null;
  const tokenEnv =
    typeof obj.tokenEnv === "string" && obj.tokenEnv.trim() ? obj.tokenEnv.trim() : null;
  if (!tokenFile && !tokenEnv && !(keychainService && keychainAccount)) {
    throw new Error(
      "Invalid dockhand-git-deploy config: configure tokenFile, tokenEnv, or keychainService + keychainAccount"
    );
  }

  return {
    label: typeof obj.label === "string" && obj.label.trim() ? obj.label.trim() : targetContainer,
    repoPath: expandHome(requireNonEmptyString(obj, "repoPath")),
    remote: typeof obj.remote === "string" && obj.remote.trim() ? obj.remote.trim() : "origin",
    branch: typeof obj.branch === "string" && obj.branch.trim() ? obj.branch.trim() : "main",
    dockhandBaseUrl: requireNonEmptyString(obj, "dockhandBaseUrl").replace(/\/+$/, ""),
    dockhandEnvId: typeof obj.dockhandEnvId === "string" && obj.dockhandEnvId.trim() ? obj.dockhandEnvId.trim() : "1",
    keychainService,
    keychainAccount,
    tokenFile,
    tokenEnv,
    targetContainer,
    dockhandContainer:
      typeof obj.dockhandContainer === "string" && obj.dockhandContainer.trim()
        ? obj.dockhandContainer.trim()
        : "dockhand",
    remoteTargetDir: requireNonEmptyString(obj, "remoteTargetDir").replace(/\/+$/, ""),
    remotePython:
      typeof obj.remotePython === "string" && obj.remotePython.trim()
        ? obj.remotePython.trim()
        : "/opt/venv/bin/python",
    stampFile,
    loadedLogPattern:
      typeof obj.loadedLogPattern === "string" && obj.loadedLogPattern.trim()
        ? obj.loadedLogPattern.trim()
        : null,
    apiProbe: parseApiProbeConfig(obj.apiProbe),
  };
}

function requireConfig(): DockhandDeployConfig {
  const cfg = loadConfigOptional();
  if (!cfg) {
    throw new Error(`Missing local workflow config ${configPath()} (see DevKit docs/t3-workflows.md)`);
  }
  return cfg;
}

function skippedShaEntryFor(targetContainer: string) {
  return store.entry(`dockhand-git-deploy/${targetContainer}/skipped-sha`, Schema.String);
}

function findBin(candidates: readonly string[], fallback: string): string {
  for (const bin of candidates) {
    if (fs.existsSync(bin)) return bin;
  }
  return fallback;
}

const GIT_BIN = findBin(["/opt/homebrew/bin/git", "/usr/bin/git", "/usr/local/bin/git"], "git");
const SECURITY_BIN = findBin(["/usr/bin/security"], "security");

function runGit(cfg: DockhandDeployConfig, args: readonly string[]): string {
  return execFileSync(GIT_BIN, [...args], {
    cwd: cfg.repoPath,
    encoding: "utf8",
    timeout: 60_000,
    maxBuffer: 50 * 1024 * 1024,
  });
}

function runGitBuffer(cfg: DockhandDeployConfig, args: readonly string[]): Buffer {
  return execFileSync(GIT_BIN, [...args], {
    cwd: cfg.repoPath,
    timeout: 60_000,
    maxBuffer: 50 * 1024 * 1024,
  });
}

function validateDockhandToken(token: string, sourceLabel: string): string {
  if (!token) {
    throw new Error(`Empty Dockhand token from ${sourceLabel}`);
  }
  // Reject whitespace, CR/LF, and non-printable characters before constructing Authorization headers
  // so fetch/Undici never raises an invalid-header error that echoes the secret value.
  if (!/^[\x21-\x7E]+$/.test(token)) {
    throw new Error(
      `Invalid Dockhand token format from ${sourceLabel} (must be printable ASCII without whitespace or newlines)`
    );
  }
  return token;
}

function readDockhandToken(cfg: DockhandDeployConfig): string {
  if (cfg.tokenFile) {
    const flags =
      fs.constants.O_RDONLY |
      (typeof fs.constants.O_NOFOLLOW === "number" ? fs.constants.O_NOFOLLOW : 0) |
      (typeof fs.constants.O_NONBLOCK === "number" ? fs.constants.O_NONBLOCK : 0);
    let fd: number;
    try {
      fd = fs.openSync(cfg.tokenFile, flags);
    } catch (err) {
      const code = (err as NodeJS.ErrnoException | undefined)?.code;
      if (code === "ELOOP") {
        throw new Error(`Dockhand tokenFile must be a regular non-symlink file: ${cfg.tokenFile}`);
      }
      throw err;
    }
    try {
      const st = fs.fstatSync(fd);
      if (!st.isFile()) {
        throw new Error(`Dockhand tokenFile must be a regular non-symlink file: ${cfg.tokenFile}`);
      }
      if (process.platform !== "win32") {
        const perm = st.mode & 0o777;
        if (perm !== 0o600 && perm !== 0o400) {
          throw new Error(
            `Dockhand tokenFile permissions must be 0600 or 0400 (got ${perm.toString(8)}); chmod 600 ${cfg.tokenFile}`
          );
        }
      }
      const token = fs.readFileSync(fd, "utf8").trim();
      return validateDockhandToken(token, `tokenFile ${cfg.tokenFile}`);
    } finally {
      fs.closeSync(fd);
    }
  }
  if (cfg.tokenEnv) {
    const token = (process.env[cfg.tokenEnv] ?? "").trim();
    return validateDockhandToken(token, `environment variable ${cfg.tokenEnv}`);
  }
  if (!cfg.keychainService || !cfg.keychainAccount) {
    throw new Error("No Dockhand credential source configured (tokenFile, tokenEnv, or keychain)");
  }
  const token = execFileSync(
    SECURITY_BIN,
    ["find-generic-password", "-s", cfg.keychainService, "-a", cfg.keychainAccount, "-w"],
    { encoding: "utf8", timeout: 15_000 }
  ).trim();
  return validateDockhandToken(
    token,
    `macOS Keychain (${cfg.keychainService}/${cfg.keychainAccount})`
  );
}

interface ExecResult {
  stdout: string;
  stderr: string;
  exitCode: number;
}

async function dockhandExec(
  cfg: DockhandDeployConfig,
  container: string,
  cmd: readonly string[]
): Promise<ExecResult> {
  const token = readDockhandToken(cfg);
  const url = `${cfg.dockhandBaseUrl}/api/containers/${encodeURIComponent(container)}/exec/run?envId=${encodeURIComponent(cfg.dockhandEnvId)}`;
  const response = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({ cmd: [...cmd] }),
    signal: AbortSignal.timeout(45_000),
  });

  const text = await response.text();
  if (!response.ok) {
    throw new Error(`Dockhand exec (${container}) HTTP ${response.status}: ${text.slice(0, 400)}`);
  }

  const parsed = JSON.parse(text) as {
    stdout?: unknown;
    stderr?: unknown;
    exitCode?: unknown;
  };
  return {
    stdout: typeof parsed.stdout === "string" ? parsed.stdout : "",
    stderr: typeof parsed.stderr === "string" ? parsed.stderr : "",
    exitCode: typeof parsed.exitCode === "number" ? parsed.exitCode : -1,
  };
}

function listExpectedTree(cfg: DockhandDeployConfig, targetSha: string): Map<string, string> {
  // -z: paths arrive unquoted, so non-ASCII and special filenames stay literal.
  const raw = runGit(cfg, ["ls-tree", "-r", "-z", targetSha]);
  const map = new Map<string, string>();
  for (const entry of raw.split("\0")) {
    if (!entry) continue;
    const tabIdx = entry.indexOf("\t");
    if (tabIdx === -1) continue;
    const [mode, entryType, sha] = entry.slice(0, tabIdx).split(" ");
    const relPath = entry.slice(tabIdx + 1);
    // shortcut: only plain 0644 files sync; executables, symlinks and submodules are rejected before any write. Upgrade when a target needs them.
    if (mode !== "100644" || entryType !== "blob" || !sha) {
      throw new Error(`Unsupported Git entry ${relPath} (mode ${mode}, type ${entryType}); only regular 100644 files can be deployed`);
    }
    map.set(relPath, sha);
  }
  return map;
}

interface RemoteTreeSnapshot {
  deployedSha: string | null;
  blobs: Record<string, string>;
}

async function readRemoteTreeSnapshot(cfg: DockhandDeployConfig): Promise<RemoteTreeSnapshot> {
  const py = [
    "import hashlib, json, os",
    `root = ${JSON.stringify(cfg.remoteTargetDir)}`,
    `stamp_name = ${JSON.stringify(cfg.stampFile)}`,
    "sha_file = os.path.join(root, stamp_name)",
    "deployed = None",
    "if os.path.isfile(sha_file):",
    "    with open(sha_file, 'r', encoding='utf-8') as f:",
    "        v = f.read().strip()",
    "        deployed = v if v else None",
    "blobs = {}",
    "for dirpath, dirnames, filenames in os.walk(root):",
    "    dirnames[:] = [d for d in dirnames if d != '__pycache__']",
    "    for fn in filenames:",
    "        if fn.endswith('.pyc'):",
    "            continue",
    "        full = os.path.join(dirpath, fn)",
    "        rel = os.path.relpath(full, root).replace(os.sep, '/')",
    "        if rel == stamp_name:",
    "            continue",
    "        with open(full, 'rb') as f:",
    "            data = f.read()",
    "        h = hashlib.sha1(f'blob {len(data)}\\0'.encode('ascii') + data).hexdigest()",
    "        blobs[rel] = h",
    "print(json.dumps({'deployedSha': deployed, 'blobs': blobs}))",
  ].join("\n");

  const res = await dockhandExec(cfg, cfg.targetContainer, [cfg.remotePython, "-c", py]);
  if (res.exitCode !== 0) {
    throw new Error(`Failed to hash remote tree (exit ${res.exitCode}): ${res.stderr.slice(0, 400)}`);
  }
  return JSON.parse(res.stdout.trim()) as RemoteTreeSnapshot;
}

function targetConfigFingerprint(cfg: DockhandDeployConfig): string {
  return crypto
    .createHash("sha256")
    .update(
      JSON.stringify({
        repoPath: cfg.repoPath,
        remote: cfg.remote,
        branch: cfg.branch,
        dockhandBaseUrl: cfg.dockhandBaseUrl,
        dockhandEnvId: cfg.dockhandEnvId,
        targetContainer: cfg.targetContainer,
        dockhandContainer: cfg.dockhandContainer,
        remoteTargetDir: cfg.remoteTargetDir,
        remotePython: cfg.remotePython,
        stampFile: cfg.stampFile,
        loadedLogPattern: cfg.loadedLogPattern,
        apiProbe: cfg.apiProbe,
      })
    )
    .digest("hex");
}

function remoteRef(cfg: DockhandDeployConfig): string {
  return `${cfg.remote}/${cfg.branch}`;
}

async function checkTargetStillCurrent(
  cfg: DockhandDeployConfig,
  expectedConfigFingerprint: string,
  expectedTargetSha: string,
  expectedPriorDeployedSha: string | null
): Promise<{ valid: boolean; reason: string }> {
  if (targetConfigFingerprint(cfg) !== expectedConfigFingerprint) {
    return {
      valid: false,
      reason: "local dockhand-git-deploy config changed mid-run; aborting deploy to avoid targeting a different container",
    };
  }
  runGit(cfg, ["fetch", cfg.remote, cfg.branch]);
  const currentRemoteSha = runGit(cfg, ["rev-parse", remoteRef(cfg)]).trim();
  if (currentRemoteSha !== expectedTargetSha) {
    return {
      valid: false,
      reason: `${remoteRef(cfg)} advanced from ${expectedTargetSha.slice(0, 10)} to ${currentRemoteSha.slice(0, 10)}; aborting stale deploy`,
    };
  }
  const remote = await readRemoteTreeSnapshot(cfg);
  if (remote.deployedSha !== expectedPriorDeployedSha) {
    return {
      valid: false,
      reason: `${cfg.stampFile} changed from ${expectedPriorDeployedSha?.slice(0, 10) ?? "none"} to ${remote.deployedSha?.slice(0, 10) ?? "none"}; aborting stale deploy`,
    };
  }
  return { valid: true, reason: "ok" };
}

async function checkRemoteIdle(cfg: DockhandDeployConfig): Promise<{ idle: boolean; activeItems: string[] }> {
  // Check child processes via /proc/<pid>/comm only (never cmdline/argv) plus
  // optional daemon job endpoints. Never return URLs, arguments, or title IDs.
  const py = [
    "import glob, json, os, urllib.request",
    "me = os.getpid()",
    "ppid = os.getppid()",
    "active = []",
    "for p in sorted(glob.glob('/proc/[0-9]*')):",
    "    pid_str = os.path.basename(p)",
    "    if not pid_str.isdigit():",
    "        continue",
    "    pid = int(pid_str)",
    "    if pid in (1, me, ppid):",
    "        continue",
    "    try:",
    "        with open(os.path.join(p, 'comm'), 'r', encoding='utf-8', errors='replace') as f:",
    "            comm = f.read().strip()",
    "    except OSError:",
    "        continue",
    "    if comm:",
    "        active.append(f'proc:{pid}:{comm}')",
    `probe = json.loads(${JSON.stringify(JSON.stringify(cfg.apiProbe))})`,
    "def dig(obj, keys):",
    "    cur = obj",
    "    for k in keys:",
    "        if not isinstance(cur, dict) or k not in cur:",
    "            return None",
    "        cur = cur[k]",
    "    return cur",
    "if probe and (probe.get('jobsUrl') or probe.get('dashboardStatusUrl')):",
    "    import yaml",
    "    with open(probe['configYamlPath'], 'r', encoding='utf-8') as f:",
    "        ycfg = yaml.safe_load(f)",
    "    api_secret = dig(ycfg, probe['secretYamlPath'])",
    "    if not isinstance(api_secret, str) or not api_secret:",
    "        raise RuntimeError('API secret missing from container config YAML')",
    "    terminal = {'completed', 'failed', 'cancelled', 'skipped'}",
    "    if probe.get('jobsUrl'):",
    "        req = urllib.request.Request(probe['jobsUrl'], headers={probe['secretHeader']: api_secret})",
    "        with urllib.request.urlopen(req, timeout=6) as r:",
    "            jobs_payload = json.loads(r.read().decode('utf-8'))",
    "        if not isinstance(jobs_payload, dict) or not isinstance(jobs_payload.get('jobs'), list):",
    "            raise RuntimeError('Malformed jobs response: missing jobs list')",
    "        for job in jobs_payload['jobs']:",
    "            if not isinstance(job, dict):",
    "                continue",
    "            status = str(job.get('status', 'unknown')).lower()",
    "            if status not in terminal:",
    "                svc = str(job.get('service', 'unknown'))",
    "                active.append(f'job:{svc}:{status}')",
    "    dash_keys = probe.get('dashboardKeyYamlPath')",
    "    if dash_keys and probe.get('dashboardStatusUrl'):",
    "        dash_key = dig(ycfg, dash_keys)",
    "        if not isinstance(dash_key, str) or not dash_key:",
    "            raise RuntimeError('Dashboard key missing from container config YAML')",
    "        dreq = urllib.request.Request(probe['dashboardStatusUrl'], headers={probe['secretHeader']: dash_key})",
    "        with urllib.request.urlopen(dreq, timeout=6) as dr:",
    "            dbody = json.loads(dr.read().decode('utf-8'))",
    "        if not isinstance(dbody, dict) or not isinstance(dbody.get('jobs'), dict):",
    "            raise RuntimeError('Malformed dashboard status response: missing jobs map')",
    "        for status_name, count in dbody['jobs'].items():",
    "            if str(status_name).lower() not in terminal and isinstance(count, int) and count > 0:",
    "                active.append(f'dashboard:job:{status_name}:{count}')",
    "print(json.dumps({'idle': len(active) == 0, 'activeItems': active}))",
  ].join("\n");

  const res = await dockhandExec(cfg, cfg.targetContainer, [cfg.remotePython, "-c", py]);
  if (res.exitCode !== 0) {
    throw new Error(`Failed to inspect idle state (exit ${res.exitCode}): ${res.stderr.slice(0, 400)}`);
  }
  return JSON.parse(res.stdout.trim()) as { idle: boolean; activeItems: string[] };
}

async function applyRemoteBatch(
  cfg: DockhandDeployConfig,
  files: ReadonlyArray<{ path: string; b64: string }>
): Promise<void> {
  const payload = zlib.gzipSync(Buffer.from(JSON.stringify({ files }), "utf8")).toString("base64");
  const py = [
    "import base64, gzip, json, os, sys, tempfile",
    `root = ${JSON.stringify(cfg.remoteTargetDir)}`,
    "data = json.loads(gzip.decompress(base64.b64decode(sys.argv[1])).decode('utf-8'))",
    "for item in data['files']:",
    "    rel = item['path']",
    "    dest = os.path.normpath(os.path.join(root, rel))",
    "    if not (dest == root or dest.startswith(root + os.sep)):",
    "        raise ValueError(f'unsafe path: {rel}')",
    "    parent = os.path.dirname(dest)",
    "    os.makedirs(parent, exist_ok=True)",
    "    raw = base64.b64decode(item['b64'])",
    "    fd, tmp = tempfile.mkstemp(prefix='.git-sync-', dir=parent)",
    "    try:",
    "        with os.fdopen(fd, 'wb') as f:",
    "            f.write(raw)",
    "        os.chmod(tmp, 0o644)",
    "        os.replace(tmp, dest)",
    "    except Exception:",
    "        if os.path.exists(tmp):",
    "            os.unlink(tmp)",
    "        raise",
    "print('OK')",
  ].join("\n");

  const res = await dockhandExec(cfg, cfg.targetContainer, [cfg.remotePython, "-c", py, payload]);
  if (res.exitCode !== 0) {
    throw new Error(`Failed to sync batch to container (exit ${res.exitCode}): ${res.stderr.slice(0, 400)}`);
  }
}

async function applyChunkedLargeFile(
  cfg: DockhandDeployConfig,
  relPath: string,
  rawBytes: Buffer
): Promise<number> {
  const token = crypto.randomBytes(6).toString("hex");
  const totalChunks = Math.ceil(rawBytes.length / MAX_CHUNK_RAW_BYTES);
  let calls = 0;

  for (let i = 0; i < totalChunks; i += 1) {
    const slice = rawBytes.subarray(i * MAX_CHUNK_RAW_BYTES, (i + 1) * MAX_CHUNK_RAW_BYTES);
    const b64 = zlib.gzipSync(slice).toString("base64");
    const isFirst = i === 0;
    const isLast = i === totalChunks - 1;

    const py = [
      "import base64, gzip, os, sys",
      `root = ${JSON.stringify(cfg.remoteTargetDir)}`,
      `rel = ${JSON.stringify(relPath)}`,
      `token = ${JSON.stringify(token)}`,
      `is_first = ${isFirst ? "True" : "False"}`,
      `is_last = ${isLast ? "True" : "False"}`,
      "dest = os.path.normpath(os.path.join(root, rel))",
      "if not (dest == root or dest.startswith(root + os.sep)):",
      "    raise ValueError(f'unsafe path: {rel}')",
      "parent = os.path.dirname(dest)",
      "os.makedirs(parent, exist_ok=True)",
      "tmp = os.path.join(parent, f'.git-chunk-{token}')",
      "chunk = gzip.decompress(base64.b64decode(sys.argv[1]))",
      "mode = 'wb' if is_first else 'ab'",
      "with open(tmp, mode) as f:",
      "    f.write(chunk)",
      "if is_last:",
      "    os.chmod(tmp, 0o644)",
      "    os.replace(tmp, dest)",
      "print('OK')",
    ].join("\n");

    const res = await dockhandExec(cfg, cfg.targetContainer, [cfg.remotePython, "-c", py, b64]);
    if (res.exitCode !== 0) {
      throw new Error(
        `Failed to write chunk ${i + 1}/${totalChunks} for ${relPath} (exit ${res.exitCode}): ${res.stderr.slice(0, 400)}`
      );
    }
    calls += 1;
  }

  return calls;
}

// Retries only `docker start`: a stopped target must not stay down because of one transient failure.
async function startTargetContainer(cfg: DockhandDeployConfig): Promise<void> {
  let lastError = "";
  for (let attempt = 1; attempt <= START_ATTEMPTS; attempt += 1) {
    try {
      const res = await dockhandExec(cfg, cfg.dockhandContainer, ["timeout", "30", "docker", "start", cfg.targetContainer]);
      if (res.exitCode === 0) return;
      lastError = `exit ${res.exitCode}: ${res.stderr.slice(0, 400)}`;
    } catch (err) {
      lastError = err instanceof Error ? err.message : String(err);
    }
    if (attempt < START_ATTEMPTS) await new Promise((r) => setTimeout(r, 10_000));
  }
  throw new Error(`docker start failed after ${START_ATTEMPTS} attempts (${lastError})`);
}

function buildDeletePy(remoteTargetDir: string, stampFile: string): string {
  return [
    "import base64, gzip, json, os, shutil, sys",
    `root = ${JSON.stringify(remoteTargetDir)}`,
    `stamp_name = ${JSON.stringify(stampFile)}`,
    "data = json.loads(gzip.decompress(base64.b64decode(sys.argv[1])).decode('utf-8'))",
    "for rel in data['paths']:",
    "    if rel == stamp_name:",
    "        continue",
    "    dest = os.path.normpath(os.path.join(root, rel))",
    "    if not dest.startswith(root + os.sep):",
    "        raise ValueError(f'unsafe delete path: {rel}')",
    "    if os.path.isfile(dest) or os.path.islink(dest):",
    "        os.unlink(dest)",
    "    cur = os.path.dirname(dest)",
    "    while cur != root and cur.startswith(root + os.sep):",
    "        # A leftover bytecode cache would otherwise keep an emptied directory alive.",
    "        try:",
    "            if os.listdir(cur) == ['__pycache__']:",
    "                shutil.rmtree(os.path.join(cur, '__pycache__'))",
    "        except OSError:",
    "            break",
    "        try:",
    "            os.rmdir(cur)",
    "        except OSError:",
    "            break",
    "        cur = os.path.dirname(cur)",
    "print('OK')",
  ].join("\n");
}

async function deleteRemoteFiles(cfg: DockhandDeployConfig, relPaths: readonly string[]): Promise<void> {
  if (relPaths.length === 0) return;
  const payload = zlib.gzipSync(Buffer.from(JSON.stringify({ paths: relPaths }), "utf8")).toString("base64");
  const py = buildDeletePy(cfg.remoteTargetDir, cfg.stampFile);

  const res = await dockhandExec(cfg, cfg.targetContainer, [cfg.remotePython, "-c", py, payload]);
  if (res.exitCode !== 0) {
    throw new Error(`Failed to delete removed files (exit ${res.exitCode}): ${res.stderr.slice(0, 400)}`);
  }
}

async function stampDeployedSha(cfg: DockhandDeployConfig, targetSha: string): Promise<void> {
  const py = [
    "import os, tempfile",
    `root = ${JSON.stringify(cfg.remoteTargetDir)}`,
    `stamp_name = ${JSON.stringify(cfg.stampFile)}`,
    `sha = ${JSON.stringify(targetSha)}`,
    "dest = os.path.join(root, stamp_name)",
    "fd, tmp = tempfile.mkstemp(prefix='.stamp-', dir=root)",
    "try:",
    "    with os.fdopen(fd, 'w', encoding='utf-8') as f:",
    "        f.write(sha + '\\n')",
    "    os.chmod(tmp, 0o644)",
    "    os.replace(tmp, dest)",
    "except Exception:",
    "    if os.path.exists(tmp):",
    "        os.unlink(tmp)",
    "    raise",
    "print('OK')",
  ].join("\n");

  const res = await dockhandExec(cfg, cfg.targetContainer, [cfg.remotePython, "-c", py]);
  if (res.exitCode !== 0) {
    throw new Error(`Failed to write ${cfg.stampFile} (exit ${res.exitCode}): ${res.stderr.slice(0, 400)}`);
  }
}

interface InspectState {
  status: string;
  health: string;
  startedAt: string;
  restartCount: number;
}

async function inspectTargetContainer(cfg: DockhandDeployConfig): Promise<InspectState> {
  const res = await dockhandExec(cfg, cfg.dockhandContainer, [
    "docker",
    "inspect",
    "--format",
    "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{.State.StartedAt}}|{{.RestartCount}}",
    cfg.targetContainer,
  ]);
  if (res.exitCode !== 0) {
    throw new Error(`docker inspect ${cfg.targetContainer} failed (exit ${res.exitCode}): ${res.stderr.slice(0, 400)}`);
  }
  const parts = res.stdout.trim().split("|");
  return {
    status: parts[0] ?? "unknown",
    health: parts[1] ?? "unknown",
    startedAt: parts[2] ?? "",
    restartCount: Number.parseInt(parts[3] ?? "0", 10) || 0,
  };
}

function detectChangedServiceTags(
  cfg: DockhandDeployConfig,
  paths: readonly string[],
  expectedTree: Map<string, string>
): string[] {
  const allServiceTags = new Set<string>();
  for (const rel of expectedTree.keys()) {
    const m = rel.match(/^([A-Z0-9_]+)\/__init__\.py$/);
    if (m?.[1]) allServiceTags.add(m[1]);
  }

  const changed = new Set<string>();
  for (const rel of paths) {
    const top = rel.split("/")[0];
    if (top && allServiceTags.has(top)) {
      changed.add(top);
    }
  }

  const list = [...changed].sort();
  if (list.length > 0) return list;
  const fallback = cfg.apiProbe?.serviceImport?.fallbackTag;
  if (fallback && allServiceTags.has(fallback)) return [fallback];
  return [...allServiceTags].sort().slice(0, 1);
}

function computeDelta(expectedTree: Map<string, string>, remoteBlobs: Record<string, string>): {
  toUpload: string[];
  toDelete: string[];
  matchedCount: number;
} {
  const toUpload: string[] = [];
  const toDelete: string[] = [];
  let matchedCount = 0;

  for (const [rel, expectedSha] of expectedTree.entries()) {
    if (remoteBlobs[rel] === expectedSha) {
      matchedCount += 1;
    } else {
      toUpload.push(rel);
    }
  }
  for (const rel of Object.keys(remoteBlobs)) {
    if (!expectedTree.has(rel)) {
      toDelete.push(rel);
    }
  }

  toUpload.sort();
  toDelete.sort();
  return { toUpload, toDelete, matchedCount };
}

const dockhandGitDeployWorkflow = workflow(
  "dockhand-git-deploy",
  {
    version: 1,
    payload: DeployInputSchema,
    asks: { deploy: "Approve Dockhand Git deploy" },
    concurrency: 1,
  },
  Effect.fn(function* (input) {
    yield* tags(["dockhand", "deploy"]);

    const plan = yield* step(
      "inspect-plan",
      {
        returns: PlanSchema,
        retry: { times: 2, schedule: Schedule.exponential("3 seconds") },
      },
      Effect.tryPromise(async () => {
        const cfg = requireConfig();
        runGit(cfg, ["fetch", cfg.remote, cfg.branch]);
        const remoteTip = runGit(cfg, ["rev-parse", remoteRef(cfg)]).trim();
        const targetSha = input.targetSha
          ? runGit(cfg, ["rev-parse", `${input.targetSha}^{commit}`]).trim()
          : remoteTip;
        if (targetSha !== remoteTip) {
          throw new Error(
            `Refusing to deploy ${targetSha.slice(0, 10)}: deploy strictly from ${remoteRef(cfg)} (${remoteTip.slice(0, 10)})`
          );
        }

        const expectedTree = listExpectedTree(cfg, targetSha);
        const remote = await readRemoteTreeSnapshot(cfg);
        const delta = computeDelta(expectedTree, remote.blobs);

        let commits: string[] = [];
        if (remote.deployedSha) {
          try {
            const logOut = runGit(cfg, [
              "log",
              "--oneline",
              "-n",
              "25",
              `${remote.deployedSha}..${targetSha}`,
            ]).trim();
            commits = logOut ? logOut.split("\n") : [];
          } catch {
            commits = [`(unable to diff from ${remote.deployedSha.slice(0, 10)})`];
          }
        } else {
          commits = [runGit(cfg, ["log", "-1", "--oneline", targetSha]).trim()];
        }

        const changedServices = detectChangedServiceTags(cfg, [...delta.toUpload, ...delta.toDelete], expectedTree);

        return {
          label: cfg.label,
          targetContainer: cfg.targetContainer,
          configFingerprint: targetConfigFingerprint(cfg),
          targetSha,
          shortTargetSha: targetSha.slice(0, 10),
          deployedSha: remote.deployedSha,
          totalExpectedFiles: expectedTree.size,
          toUpload: delta.toUpload,
          toDelete: delta.toDelete,
          changedServices,
          commits,
        };
      })
    );

    yield* title(`Deploy ${plan.label} ${plan.shortTargetSha} → ${plan.targetContainer}`);

    if (
      !input.force &&
      plan.deployedSha === plan.targetSha &&
      plan.toUpload.length === 0 &&
      plan.toDelete.length === 0
    ) {
      return yield* skip(`${plan.targetContainer} already matches ${plan.shortTargetSha}`);
    }

    if (input.skipApproval === false) {
      const answer = yield* ask("approve-deploy", {
        kind: "deploy",
        title: `Deploy ${plan.label} ${plan.shortTargetSha} to ${plan.targetContainer}? (${plan.toUpload.length} upload, ${plan.toDelete.length} delete)`,
        choices: ["deploy", "skip"],
        timeout: "2 days",
        data: {
          targetSha: plan.targetSha,
          deployedSha: plan.deployedSha,
          commits: plan.commits,
          uploadCount: plan.toUpload.length,
          deleteCount: plan.toDelete.length,
          changedServices: plan.changedServices,
          toUpload: plan.toUpload.slice(0, 40),
          toDelete: plan.toDelete.slice(0, 40),
        },
      });

      if (Option.isNone(answer)) {
        return yield* stop("deploy approval timed out");
      }
      if (answer.value.choice !== "deploy") {
        yield* step(
          "record-skipped-sha",
          { returns: Schema.Void },
          skippedShaEntryFor(plan.targetContainer).set(plan.targetSha)
        );
        return yield* stop(`deploy skipped for ${plan.shortTargetSha}`);
      }
    }

    const result = yield* within(
      `dockhand-deploy:${plan.targetContainer}`,
      { limit: 1 },
      Effect.gen(function* () {
        const recheck = yield* step(
          "revalidate-target",
          {
            returns: RevalidateSchema,
            retry: { times: 2, schedule: Schedule.exponential("3 seconds") },
          },
          Effect.tryPromise(() =>
            checkTargetStillCurrent(requireConfig(), plan.configFingerprint, plan.targetSha, plan.deployedSha)
          )
        );

        if (!recheck.valid) {
          return yield* stop(recheck.reason);
        }

        let isIdle = false;
        let lastActive: readonly string[] = [];

        for (let attempt = 1; attempt <= MAX_IDLE_WAIT_ATTEMPTS; attempt += 1) {
          const check = yield* step(
            `check-idle-${attempt}`,
            {
              returns: IdleCheckSchema,
              retry: { times: 2, schedule: Schedule.exponential("3 seconds") },
            },
            Effect.tryPromise(() => checkRemoteIdle(requireConfig()))
          );

          if (check.idle) {
            isIdle = true;
            break;
          }
          lastActive = check.activeItems;
          if (attempt < MAX_IDLE_WAIT_ATTEMPTS) {
            yield* sleep(`wait-idle-${attempt}`, "2 minutes");
          }
        }

        if (!isIdle) {
          return yield* stop(
            `${plan.targetContainer} still busy after ${MAX_IDLE_WAIT_ATTEMPTS * 2}m: ${lastActive.join("; ")}`
          );
        }

        const synced = yield* step(
          "sync-files",
          {
            returns: SyncFilesResultSchema,
            retry: { times: 2, schedule: Schedule.exponential("5 seconds") },
          },
          Effect.tryPromise(async () => {
            const cfg = requireConfig();
            const guard = await checkTargetStillCurrent(cfg, plan.configFingerprint, plan.targetSha, plan.deployedSha);
            if (!guard.valid) {
              return { abortedReason: guard.reason, uploadedFiles: 0, deletedFiles: 0, batchesSent: 0 };
            }

            const expectedTree = listExpectedTree(cfg, plan.targetSha);
            const remote = await readRemoteTreeSnapshot(cfg);
            const delta = computeDelta(expectedTree, remote.blobs);

            // Delete first: an obsolete file or directory may occupy a path the new tree needs.
            if (delta.toDelete.length > 0) {
              await deleteRemoteFiles(cfg, delta.toDelete);
            }

            let batchesSent = 0;
            let pending: Array<{ path: string; b64: string }> = [];

            const flushPending = async () => {
              if (pending.length === 0) return;
              await applyRemoteBatch(cfg, pending);
              batchesSent += 1;
              pending = [];
            };

            for (const rel of delta.toUpload) {
              const rawBytes = runGitBuffer(cfg, ["show", `${plan.targetSha}:${rel}`]);
              const item = { path: rel, b64: rawBytes.toString("base64") };
              const singlePayloadLen = zlib
                .gzipSync(Buffer.from(JSON.stringify({ files: [item] }), "utf8"))
                .toString("base64").length;

              if (singlePayloadLen > MAX_BATCH_B64_BYTES) {
                await flushPending();
                batchesSent += await applyChunkedLargeFile(cfg, rel, rawBytes);
                continue;
              }

              const candidate = [...pending, item];
              const candidateLen = zlib
                .gzipSync(Buffer.from(JSON.stringify({ files: candidate }), "utf8"))
                .toString("base64").length;

              if (pending.length > 0 && candidateLen > MAX_BATCH_B64_BYTES) {
                await flushPending();
              }
              pending.push(item);
            }

            await flushPending();

            return {
              abortedReason: null,
              uploadedFiles: delta.toUpload.length,
              deletedFiles: delta.toDelete.length,
              batchesSent,
            };
          })
        );

        if (synced.abortedReason) {
          return yield* stop(synced.abortedReason);
        }

        const verifiedTree = yield* step(
          "verify-blobs",
          {
            returns: VerifyBlobsResultSchema,
            retry: { times: 2, schedule: Schedule.exponential("3 seconds") },
          },
          Effect.tryPromise(async () => {
            const cfg = requireConfig();
            const guard = await checkTargetStillCurrent(cfg, plan.configFingerprint, plan.targetSha, plan.deployedSha);
            if (!guard.valid) {
              return { abortedReason: guard.reason, expectedCount: 0, remoteCount: 0, matchedCount: 0 };
            }

            const expectedTree = listExpectedTree(cfg, plan.targetSha);
            const remote = await readRemoteTreeSnapshot(cfg);
            const delta = computeDelta(expectedTree, remote.blobs);

            if (delta.toUpload.length > 0 || delta.toDelete.length > 0) {
              throw new Error(
                `Remote tree mismatch after sync: missing/mismatched=${delta.toUpload.slice(0, 10).join(",")} extra=${delta.toDelete.slice(0, 10).join(",")}`
              );
            }

            return {
              abortedReason: null,
              expectedCount: expectedTree.size,
              remoteCount: Object.keys(remote.blobs).length,
              matchedCount: delta.matchedCount,
            };
          })
        );

        if (verifiedTree.abortedReason) {
          return yield* stop(verifiedTree.abortedReason);
        }

        const preRestart = yield* step(
          "capture-pre-restart",
          {
            returns: PreRestartStateSchema,
            retry: { times: 2, schedule: Schedule.exponential("3 seconds") },
          },
          Effect.tryPromise(() => {
            const cfg = requireConfig();
            if (targetConfigFingerprint(cfg) !== plan.configFingerprint) {
              throw new Error(
                "local dockhand-git-deploy config changed mid-run; refusing to inspect a different container"
              );
            }
            return inspectTargetContainer(cfg);
          })
        );

        const restarted = yield* step(
          "restart-container",
          { returns: RestartResultSchema },
          Effect.tryPromise(async () => {
            const cfg = requireConfig();
            if (targetConfigFingerprint(cfg) !== plan.configFingerprint) {
              return {
                abortedReason:
                  "local dockhand-git-deploy config changed mid-run; aborting restart to avoid targeting a different container",
                priorStartedAt: preRestart.startedAt,
                newStartedAt: preRestart.startedAt,
                status: preRestart.status,
                health: preRestart.health,
                restartCount: preRestart.restartCount,
                reusedCompletedRestart: false,
                loadedServicesLine: null,
              };
            }
            const current = await inspectTargetContainer(cfg);
            let reusedCompletedRestart = false;

            if (current.startedAt !== preRestart.startedAt && current.status === "running") {
              reusedCompletedRestart = true;
            } else if (current.status !== "running") {
              // Start even if the branch advanced: the verified plan target is on disk and
              // a stopped container blocks every later poll. The next poll deploys the newer tip.
              await startTargetContainer(cfg);
            } else {
              const guard = await checkTargetStillCurrent(
                cfg,
                plan.configFingerprint,
                plan.targetSha,
                plan.deployedSha
              );
              if (!guard.valid) {
                return {
                  abortedReason: guard.reason,
                  priorStartedAt: preRestart.startedAt,
                  newStartedAt: current.startedAt,
                  status: current.status,
                  health: current.health,
                  restartCount: current.restartCount,
                  reusedCompletedRestart: false,
                  loadedServicesLine: null,
                };
              }

              const idleNow = await checkRemoteIdle(cfg);
              if (!idleNow.idle) {
                throw new Error(
                  `Refusing to restart ${cfg.targetContainer} while work is active: ${idleNow.activeItems.join("; ")}`
                );
              }

              let stopError: string | null = null;
              try {
                const stopRes = await dockhandExec(cfg, cfg.dockhandContainer, [
                  "timeout",
                  "30",
                  "docker",
                  "stop",
                  "-t",
                  "15",
                  cfg.targetContainer,
                ]);
                if (stopRes.exitCode !== 0) {
                  stopError = `exit ${stopRes.exitCode}: ${stopRes.stderr.slice(0, 400)}`;
                }
              } catch (err) {
                stopError = err instanceof Error ? err.message : String(err);
              }
              // Start even after a failed stop: the stop may have landed, and starting a running container is a no-op.
              await startTargetContainer(cfg);
              if (stopError) {
                throw new Error(`docker stop failed (${stopError}); target was started again`);
              }
            }

            let after = await inspectTargetContainer(cfg);
            for (let i = 0; i < 30; i += 1) {
              if (
                after.status === "running" &&
                (after.health === "healthy" || after.health === "none") &&
                after.startedAt !== preRestart.startedAt
              ) {
                break;
              }
              await new Promise((r) => setTimeout(r, 3000));
              after = await inspectTargetContainer(cfg);
            }

            if (after.status !== "running" || after.startedAt === preRestart.startedAt) {
              throw new Error(
                `${cfg.targetContainer} did not reach running with new StartedAt: ${JSON.stringify(after)}`
              );
            }
            if (after.health !== "healthy" && after.health !== "none") {
              throw new Error(`${cfg.targetContainer} health is ${after.health} after restart`);
            }
            if (after.restartCount !== 0) {
              throw new Error(`${cfg.targetContainer} RestartCount is ${after.restartCount} after restart`);
            }

            const loadedPattern = cfg.loadedLogPattern ? new RegExp(cfg.loadedLogPattern, "i") : null;
            let loadedServicesLine: string | null = null;
            let combinedLogs = "";
            for (let attempt = 1; ; attempt += 1) {
              const logsRes = await dockhandExec(cfg, cfg.dockhandContainer, [
                "docker",
                "logs",
                "--since",
                after.startedAt,
                "--tail",
                "120",
                cfg.targetContainer,
              ]);
              if (logsRes.exitCode !== 0) {
                throw new Error(`docker logs failed (exit ${logsRes.exitCode}): ${logsRes.stderr.slice(0, 400)}`);
              }
              combinedLogs = `${logsRes.stdout}\n${logsRes.stderr}`;
              if (combinedLogs.includes("Traceback (most recent call last)")) {
                throw new Error(`Startup traceback detected in logs:\n${combinedLogs.slice(-800)}`);
              }
              if (!loadedPattern) break;
              const loadedMatch = combinedLogs.match(loadedPattern);
              if (loadedMatch) {
                loadedServicesLine = loadedMatch[0].trim();
                break;
              }
              if (attempt >= STARTUP_LOG_WAIT_ATTEMPTS) {
                throw new Error(
                  `Startup logs missing pattern /${cfg.loadedLogPattern}/i after ${STARTUP_LOG_WAIT_ATTEMPTS * 3}s:\n${combinedLogs.slice(-600)}`
                );
              }
              await new Promise((r) => setTimeout(r, 3000));
            }

            return {
              abortedReason: null,
              priorStartedAt: preRestart.startedAt,
              newStartedAt: after.startedAt,
              status: after.status,
              health: after.health,
              restartCount: after.restartCount,
              reusedCompletedRestart,
              loadedServicesLine,
            };
          })
        );

        if (restarted.abortedReason) {
          return yield* stop(restarted.abortedReason);
        }

        const liveCheck = yield* step(
          "verify-live",
          {
            returns: LiveVerifyResultSchema,
            retry: { times: 2, schedule: Schedule.exponential("5 seconds") },
          },
          Effect.tryPromise(async () => {
            const cfg = requireConfig();
            if (targetConfigFingerprint(cfg) !== plan.configFingerprint) {
              throw new Error(
                "local dockhand-git-deploy config changed mid-run; refusing to verify a different container"
              );
            }
            if (!cfg.apiProbe) {
              return {
                checkedApi: false,
                healthStatus: null,
                apiServicesStatus: null,
                daemonServiceCount: 0,
                loadErrorCount: 0,
                registeredInDaemon: [],
                verifiedServices: [],
              };
            }

            const tagsToCheck =
              plan.changedServices.length > 0
                ? plan.changedServices
                : cfg.apiProbe.serviceImport?.fallbackTag
                  ? [cfg.apiProbe.serviceImport.fallbackTag]
                  : [];

            const py = [
              "import importlib, inspect, json, urllib.request, yaml",
              `probe = json.loads(${JSON.stringify(JSON.stringify(cfg.apiProbe))})`,
              `tags = json.loads(${JSON.stringify(JSON.stringify(tagsToCheck))})`,
              "def dig(obj, keys):",
              "    cur = obj",
              "    for k in keys:",
              "        if not isinstance(cur, dict) or k not in cur:",
              "            return None",
              "        cur = cur[k]",
              "    return cur",
              "with open(probe['configYamlPath'], 'r', encoding='utf-8') as f:",
              "    ycfg = yaml.safe_load(f)",
              "api_secret = dig(ycfg, probe['secretYamlPath'])",
              "if not isinstance(api_secret, str) or not api_secret:",
              "    raise RuntimeError('API secret missing from container config YAML')",
              "headers = {probe['secretHeader']: api_secret}",
              "req_health = urllib.request.Request(probe['healthUrl'], headers=headers)",
              "with urllib.request.urlopen(req_health, timeout=6) as r:",
              "    health_status = r.status",
              "api_services_status = None",
              "daemon_tags = set()",
              "load_error_count = 0",
              "if probe.get('servicesUrl'):",
              "    req_services = urllib.request.Request(probe['servicesUrl'], headers=headers)",
              "    with urllib.request.urlopen(req_services, timeout=6) as r:",
              "        api_services_status = r.status",
              "        api_services_body = json.loads(r.read().decode('utf-8'))",
              "    services_list = api_services_body.get('services') if isinstance(api_services_body, dict) else None",
              "    load_errors = api_services_body.get('load_errors') if isinstance(api_services_body, dict) else None",
              "    if not isinstance(services_list, list) or len(services_list) == 0:",
              "        raise RuntimeError(f'services endpoint returned empty or malformed list: {api_services_body!r}')",
              "    if not isinstance(load_errors, list):",
              "        raise RuntimeError(f'services endpoint missing or malformed load_errors list: {api_services_body!r}')",
              "    if len(load_errors) > 0:",
              "        raise RuntimeError(f'services endpoint reported {len(load_errors)} load errors: {load_errors[:5]!r}')",
              "    load_error_count = len(load_errors)",
              "    daemon_tags = {item['tag'].upper() for item in services_list if isinstance(item, dict) and isinstance(item.get('tag'), str)}",
              "    if not daemon_tags:",
              "        raise RuntimeError('services endpoint returned zero valid service tags')",
              "verified = []",
              "registered_in_daemon = []",
              "si = probe.get('serviceImport')",
              "loader_cls = None",
              "if si:",
              "    mod = importlib.import_module(si['module'])",
              "    loader_cls = getattr(mod, si['className'])",
              "for tag in tags:",
              "    if probe.get('servicesUrl'):",
              "        if tag.upper() not in daemon_tags:",
              "            raise RuntimeError(f'{tag} is missing from live daemon services catalogue')",
              "        registered_in_daemon.append(tag)",
              "    if si and loader_cls is not None:",
              "        loaded = getattr(loader_cls, si['loadMethod'])(tag)",
              "        src = inspect.getsourcefile(loaded) or ''",
              "        expected = si['expectedPathTemplate'].replace('{tag}', tag)",
              "        if src != expected:",
              "            raise RuntimeError(f'{tag} loaded from {src!r}, expected {expected!r}')",
              "        verified.append({'tag': tag, 'sourceFile': src})",
              "print(json.dumps({",
              "    'checkedApi': True,",
              "    'healthStatus': health_status,",
              "    'apiServicesStatus': api_services_status,",
              "    'daemonServiceCount': len(daemon_tags),",
              "    'loadErrorCount': load_error_count,",
              "    'registeredInDaemon': registered_in_daemon,",
              "    'verifiedServices': verified,",
              "}))",
            ].join("\n");

            const res = await dockhandExec(cfg, cfg.targetContainer, [cfg.remotePython, "-c", py]);
            if (res.exitCode !== 0) {
              throw new Error(`Post-deploy live check failed (exit ${res.exitCode}): ${res.stderr.slice(0, 500)}`);
            }
            const parsed = JSON.parse(res.stdout.trim()) as {
              checkedApi: boolean;
              healthStatus: number | null;
              apiServicesStatus: number | null;
              daemonServiceCount: number;
              loadErrorCount: number;
              registeredInDaemon: string[];
              verifiedServices: Array<{ tag: string; sourceFile: string }>;
            };
            if (parsed.healthStatus !== 200) {
              throw new Error(`Expected 200 from health check, got ${parsed.healthStatus}`);
            }
            if (cfg.apiProbe.servicesUrl && parsed.apiServicesStatus !== 200) {
              throw new Error(`Expected 200 from services check, got ${parsed.apiServicesStatus}`);
            }
            return parsed;
          })
        );

        const stamped = yield* step(
          "stamp-deployed-sha",
          {
            returns: StampResultSchema,
            retry: { times: 2, schedule: Schedule.exponential("3 seconds") },
          },
          Effect.tryPromise(async () => {
            const cfg = requireConfig();
            if (targetConfigFingerprint(cfg) !== plan.configFingerprint) {
              return {
                abortedReason:
                  "local dockhand-git-deploy config changed mid-run; refusing to stamp a different container",
                stampedSha: null,
              };
            }
            runGit(cfg, ["fetch", cfg.remote, cfg.branch]);
            const currentRemoteSha = runGit(cfg, ["rev-parse", remoteRef(cfg)]).trim();
            if (currentRemoteSha !== plan.targetSha) {
              return {
                abortedReason: `${remoteRef(cfg)} advanced from ${plan.shortTargetSha} to ${currentRemoteSha.slice(0, 10)}; refusing to stamp stale SHA`,
                stampedSha: null,
              };
            }
            const remote = await readRemoteTreeSnapshot(cfg);
            const delta = computeDelta(listExpectedTree(cfg, plan.targetSha), remote.blobs);
            if (delta.toUpload.length > 0 || delta.toDelete.length > 0) {
              throw new Error(
                `Remote tree drifted before stamping ${cfg.stampFile}: missing/mismatched=${delta.toUpload.slice(0, 10).join(",")} extra=${delta.toDelete.slice(0, 10).join(",")}`
              );
            }
            if (remote.deployedSha === plan.targetSha) {
              return { abortedReason: null, stampedSha: plan.targetSha };
            }
            if (remote.deployedSha !== plan.deployedSha) {
              return {
                abortedReason: `${cfg.stampFile} changed from ${plan.deployedSha?.slice(0, 10) ?? "none"} to ${remote.deployedSha?.slice(0, 10) ?? "none"}; refusing to overwrite newer stamp`,
                stampedSha: null,
              };
            }
            await stampDeployedSha(cfg, plan.targetSha);
            return { abortedReason: null, stampedSha: plan.targetSha };
          })
        );

        if (stamped.abortedReason) {
          return yield* stop(stamped.abortedReason);
        }

        yield* step(
          "clear-skipped-sha",
          { returns: Schema.Void },
          skippedShaEntryFor(plan.targetContainer).delete
        );

        return {
          previousSha: plan.deployedSha,
          deployedSha: stamped.stampedSha,
          synced,
          verifiedTree,
          restarted,
          liveCheck,
        };
      })
    );

    return result;
  })
);

const pollDockhandGitDeployWorkflow = workflow(
  "dockhand-git-deploy-poll",
  {
    version: 1,
    payload: Tick,
    triggers: [every("15 minutes")],
    concurrency: 1,
  },
  Effect.fn(function* (tick, run) {
    yield* title(`Dockhand deploy check ${tick.scheduledAt.slice(0, 16)}`);
    yield* tags(["dockhand", "deploy", "poll"]);

    const check = yield* step(
      "check-remote-drift",
      {
        returns: PollCheckSchema,
        retry: { times: 2, schedule: Schedule.exponential("5 seconds") },
      },
      Effect.gen(function* () {
        const cfg = loadConfigOptional();
        if (!cfg || !fs.existsSync(cfg.repoPath)) {
          return {
            configured: false,
            label: cfg?.label ?? "unconfigured",
            targetContainer: cfg?.targetContainer ?? "",
            targetSha: "",
            deployedSha: null,
            skippedSha: null,
            driftCount: 0,
            needsDeploy: false,
            reason: !cfg
              ? `not configured (missing ${configPath()})`
              : `configured repoPath not found on this machine`,
          };
        }

        const skippedOpt = yield* skippedShaEntryFor(cfg.targetContainer).get;
        const skippedSha = Option.isNone(skippedOpt) ? null : skippedOpt.value;

        const live = yield* Effect.tryPromise(async () => {
          runGit(cfg, ["fetch", cfg.remote, cfg.branch]);
          const targetSha = runGit(cfg, ["rev-parse", remoteRef(cfg)]).trim();
          const expectedTree = listExpectedTree(cfg, targetSha);
          const remote = await readRemoteTreeSnapshot(cfg);
          const delta = computeDelta(expectedTree, remote.blobs);
          return {
            targetSha,
            deployedSha: remote.deployedSha,
            driftCount: delta.toUpload.length + delta.toDelete.length,
          };
        });

        if (live.deployedSha === live.targetSha && live.driftCount === 0) {
          return {
            configured: true,
            label: cfg.label,
            targetContainer: cfg.targetContainer,
            targetSha: live.targetSha,
            deployedSha: live.deployedSha,
            skippedSha,
            driftCount: 0,
            needsDeploy: false,
            reason: `${cfg.targetContainer} already matches ${live.targetSha.slice(0, 10)} (0 file drift)`,
          };
        }
        if (skippedSha === live.targetSha) {
          return {
            configured: true,
            label: cfg.label,
            targetContainer: cfg.targetContainer,
            targetSha: live.targetSha,
            deployedSha: live.deployedSha,
            skippedSha,
            driftCount: live.driftCount,
            needsDeploy: false,
            reason: `SHA ${live.targetSha.slice(0, 10)} previously skipped`,
          };
        }
        return {
          configured: true,
          label: cfg.label,
          targetContainer: cfg.targetContainer,
          targetSha: live.targetSha,
          deployedSha: live.deployedSha,
          skippedSha,
          driftCount: live.driftCount,
          needsDeploy: true,
          reason:
            live.deployedSha !== live.targetSha
              ? `${remoteRef(cfg)} (${live.targetSha.slice(0, 10)}) differs from ${cfg.targetContainer} (${live.deployedSha?.slice(0, 10) ?? "none"})`
              : `${cfg.targetContainer} file drift detected (${live.driftCount} files) at ${live.targetSha.slice(0, 10)}`,
        };
      })
    );

    if (!check.configured || !check.needsDeploy) {
      return yield* skip(check.reason);
    }

    const started = yield* step(
      "start-deploy",
      { returns: Schema.Struct({ runId: Schema.String, targetSha: Schema.String, reused: Schema.Boolean }) },
      Effect.gen(function* () {
        const prefix = `dockhand-deploy-${check.targetContainer}-${check.targetSha}/`;
        const existing = yield* runs({ workflow: dockhandGitDeployWorkflow, keyPrefix: prefix });
        const active = existing.find(
          (r) => r.status === "running" || r.status === "waiting" || r.status === "paused"
        );
        if (active) {
          return { runId: active.id, targetSha: check.targetSha, reused: true };
        }
        const key = `${prefix}${run.id}`;
        const child = yield* start(
          dockhandGitDeployWorkflow,
          { targetSha: check.targetSha, skipApproval: true, force: false },
          { key }
        );
        return { runId: child.runId, targetSha: check.targetSha, reused: false };
      })
    );

    return started;
  })
);

export {
  dockhandGitDeployWorkflow,
  pollDockhandGitDeployWorkflow,
  listExpectedTree,
  buildDeletePy,
  readDockhandToken,
};
export default dockhandGitDeployWorkflow;
