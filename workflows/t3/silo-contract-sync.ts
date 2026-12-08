import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const {
  workflow,
  step,
  agent,
  ask,
  title,
  tags,
  stop,
  skip,
  start,
  runs,
  store,
  daily,
  Tick,
} = T3;

const TVOS_APIV2_PATHS = [
  "contracts/api/v2/fixtures",
  "contracts/api/v2/fixtures.schema.json",
  "docs/design/schemas/client-diagnostics/v1",
] as const;

const TVOS_SETTINGS_PATHS = ["contracts/settings/v1"] as const;

const TIZEN_PLAYBACK_SCHEMA_PATHS = ["docs/design/schemas/playback-v3"] as const;

interface SiloContractSyncConfig {
  siloServerRepo: string;
  siloServerRemote: string;
  siloServerBranch: string;
  augerTvosRepo: string;
  augerTizenRepo: string;
  tvosEnvironmentId: string | null;
  tvosProject: string | null;
  tvosServerRepo: string | null;
  tizenEnvironmentId: string | null;
  tizenProject: string | null;
  tizenServerRepo: string | null;
}

const ClientKeySchema = Schema.Literals(["tvos", "tizen"]);

const SyncInputSchema = Schema.Struct({
  targetRef: Schema.optional(Schema.String),
  clients: Schema.optional(Schema.Array(ClientKeySchema)),
  skipApproval: Schema.optional(Schema.Boolean),
});

const ClientDriftSchema = Schema.Struct({
  drifted: Schema.Boolean,
  pinnedSha: Schema.NullOr(Schema.String),
  secondaryPinnedSha: Schema.NullOr(Schema.String),
  changedFiles: Schema.Array(Schema.String),
  settingsChangedFiles: Schema.Array(Schema.String),
  commits: Schema.Array(Schema.String),
});

const DriftReportSchema = Schema.Struct({
  siloServerRepo: Schema.String,
  augerTvosRepo: Schema.String,
  augerTizenRepo: Schema.String,
  targetSha: Schema.String,
  shortTargetSha: Schema.String,
  tvos: ClientDriftSchema,
  tizen: ClientDriftSchema,
});

const DriftReportV5Schema = Schema.Struct({
  siloServerRepo: Schema.String,
  siloServerRemote: Schema.String,
  siloServerBranch: Schema.String,
  augerTvosRepo: Schema.String,
  augerTizenRepo: Schema.String,
  tvosEnvironmentId: Schema.NullOr(Schema.String),
  tvosProject: Schema.String,
  tvosServerRepo: Schema.String,
  tizenEnvironmentId: Schema.NullOr(Schema.String),
  tizenProject: Schema.String,
  tizenServerRepo: Schema.String,
  targetSha: Schema.String,
  shortTargetSha: Schema.String,
  tvos: ClientDriftSchema,
  tizen: ClientDriftSchema,
});

const DailyCheckSchema = Schema.Struct({
  configured: Schema.Boolean,
  targetSha: Schema.String,
  handledTvosSha: Schema.NullOr(Schema.String),
  handledTizenSha: Schema.NullOr(Schema.String),
  shouldRun: Schema.Boolean,
  driftedClients: Schema.Array(ClientKeySchema),
  reason: Schema.String,
});

const ClientSyncResultSchema = Schema.Struct({
  client: ClientKeySchema,
  status: Schema.Literals(["pr_opened", "no_changes", "blocked"]),
  branch: Schema.NullOr(Schema.String),
  prUrl: Schema.NullOr(Schema.String),
  issueUrl: Schema.NullOr(Schema.String),
  testsRun: Schema.String,
  summary: Schema.String,
});

const tvosHandledShaEntry = store.entry("silo-contract-sync/handled-sha/tvos", Schema.String);
const tizenHandledShaEntry = store.entry("silo-contract-sync/handled-sha/tizen", Schema.String);

function workflowsRoot(): string {
  const configured = process.env.T3CODE_WORKFLOWS;
  if (configured && configured.trim() !== "") return expandHome(configured.trim());
  return path.join(os.homedir(), ".t3", "workflows");
}

function configPath(): string {
  return path.join(workflowsRoot(), ".config", "silo-contract-sync.json");
}

function expandHome(inputPath: string): string {
  if (inputPath === "~") return os.homedir();
  if (inputPath.startsWith("~/")) return path.join(os.homedir(), inputPath.slice(2));
  return inputPath;
}

function requireNonEmptyString(obj: Record<string, unknown>, key: string): string {
  const value = obj[key];
  if (typeof value !== "string" || value.trim() === "") {
    throw new Error(`Invalid silo-contract-sync config: missing non-empty string "${key}"`);
  }
  return value.trim();
}

function optionalNonEmptyString(obj: Record<string, unknown>, key: string): string | null {
  const value = obj[key];
  if (value === undefined || value === null) return null;
  if (typeof value !== "string" || value.trim() === "") {
    throw new Error(`Invalid silo-contract-sync config: "${key}" must be a non-empty string when set`);
  }
  return value.trim();
}

function optionalRemoteProject(obj: Record<string, unknown>, key: string): string | null {
  const val = optionalNonEmptyString(obj, key);
  if (val !== null && val.startsWith("~")) {
    throw new Error(
      `Invalid silo-contract-sync config: "${key}" must be a destination-host absolute path or a T3 project ID, not a tilde path`
    );
  }
  return val;
}

function optionalAbsolutePath(obj: Record<string, unknown>, key: string): string | null {
  const val = optionalNonEmptyString(obj, key);
  if (val !== null && !val.startsWith("/")) {
    throw new Error(
      `Invalid silo-contract-sync config: "${key}" must be a destination-host absolute path (starting with "/")`
    );
  }
  return val;
}

export function parseSiloConfig(raw: unknown): SiloContractSyncConfig {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error("Invalid silo-contract-sync config: expected JSON object");
  }
  const obj = raw as Record<string, unknown>;
  const tvosEnvironmentId = optionalNonEmptyString(obj, "tvosEnvironmentId");
  const tvosProject = optionalRemoteProject(obj, "tvosProject");
  const tvosServerRepo = optionalAbsolutePath(obj, "tvosServerRepo");
  const tizenEnvironmentId = optionalNonEmptyString(obj, "tizenEnvironmentId");
  const tizenProject = optionalRemoteProject(obj, "tizenProject");
  const tizenServerRepo = optionalAbsolutePath(obj, "tizenServerRepo");

  if (tvosEnvironmentId && (!tvosProject || !tvosServerRepo)) {
    throw new Error(
      'Invalid silo-contract-sync config: "tvosEnvironmentId" requires both "tvosProject" and "tvosServerRepo" so remote dispatch never receives local host paths'
    );
  }
  if (tizenEnvironmentId && (!tizenProject || !tizenServerRepo)) {
    throw new Error(
      'Invalid silo-contract-sync config: "tizenEnvironmentId" requires both "tizenProject" and "tizenServerRepo" so remote dispatch never receives local host paths'
    );
  }

  return {
    siloServerRepo: expandHome(requireNonEmptyString(obj, "siloServerRepo")),
    siloServerRemote:
      typeof obj.siloServerRemote === "string" && obj.siloServerRemote.trim()
        ? obj.siloServerRemote.trim()
        : "upstream",
    siloServerBranch:
      typeof obj.siloServerBranch === "string" && obj.siloServerBranch.trim()
        ? obj.siloServerBranch.trim()
        : "main",
    augerTvosRepo: expandHome(requireNonEmptyString(obj, "augerTvosRepo")),
    augerTizenRepo: expandHome(requireNonEmptyString(obj, "augerTizenRepo")),
    tvosEnvironmentId,
    tvosProject,
    tvosServerRepo,
    tizenEnvironmentId,
    tizenProject,
    tizenServerRepo,
  };
}

function loadConfigOptional(): SiloContractSyncConfig | null {
  const file = configPath();
  if (!fs.existsSync(file)) return null;
  const raw = JSON.parse(fs.readFileSync(file, "utf8")) as unknown;
  return parseSiloConfig(raw);
}

function requireConfig(): SiloContractSyncConfig {
  const cfg = loadConfigOptional();
  if (!cfg) {
    throw new Error(`Missing local workflow config ${configPath()} (see DevKit docs/t3-workflows.md)`);
  }
  return cfg;
}

function findBin(candidates: readonly string[], fallback: string): string {
  for (const bin of candidates) {
    if (fs.existsSync(bin)) return bin;
  }
  return fallback;
}

const GIT_BIN = findBin(["/opt/homebrew/bin/git", "/usr/bin/git", "/usr/local/bin/git"], "git");

function runGit(repo: string, args: readonly string[]): string {
  return execFileSync(GIT_BIN, [...args], {
    cwd: repo,
    encoding: "utf8",
    timeout: 60_000,
    maxBuffer: 50 * 1024 * 1024,
  });
}

function runGitBuffer(repo: string, args: readonly string[]): Buffer {
  return execFileSync(GIT_BIN, [...args], {
    cwd: repo,
    timeout: 60_000,
    maxBuffer: 50 * 1024 * 1024,
  });
}

function tryGitShow(repo: string, spec: string): string | null {
  try {
    return runGit(repo, ["show", spec]);
  } catch {
    return null;
  }
}

function hasGitCommit(repo: string, sha: string | null): boolean {
  if (!sha) return false;
  try {
    return runGit(repo, ["cat-file", "-t", sha]).trim() === "commit";
  } catch {
    return false;
  }
}

function listTreeBlobs(repo: string, ref: string, subPath: string): Map<string, string> {
  const map = new Map<string, string>();
  // Let Git failures throw: an empty map here would read as upstream deletions.
  const raw = runGit(repo, ["ls-tree", "-r", ref, "--", subPath]);
  const prefix = subPath.endsWith("/") ? subPath : `${subPath}/`;
  for (const line of raw.split("\n")) {
    if (!line.trim()) continue;
    const tabIdx = line.indexOf("\t");
    if (tabIdx === -1) continue;
    const meta = line.slice(0, tabIdx).split(/\s+/);
    const fullPath = line.slice(tabIdx + 1);
    if (meta[1] !== "blob" || !meta[2]) continue;
    const rel =
      fullPath === subPath ? fullPath : fullPath.startsWith(prefix) ? fullPath.slice(prefix.length) : fullPath;
    map.set(rel, meta[2]);
  }
  return map;
}

function parseBashArray(scriptText: string | null, varName: string): string[] {
  if (!scriptText) return [];
  const regex = new RegExp(`${varName}=\\(([\\s\\S]*?)\\)`);
  const block = scriptText.match(regex);
  if (!block?.[1]) return [];
  const out: string[] = [];
  for (const line of block[1].split("\n")) {
    for (const word of line.replace(/#.*$/, "").trim().split(/\s+/)) {
      const name = word.replace(/^(['"])(.*)\1$/, "$2");
      if (name) out.push(name);
    }
  }
  return out;
}

function parseTvosApiPin(sourceText: string | null): string | null {
  if (!sourceText) return null;
  const m = sourceText.match(/Server commit:\s*([0-9a-f]{40})/i);
  return m?.[1] ?? null;
}

function parseTvosSettingsPin(sourceText: string | null): string | null {
  if (!sourceText) return null;
  const m = sourceText.match(/manifest\.json\s+commit=([0-9a-f]{40})/i);
  return m?.[1] ?? null;
}

function parseTizenPin(sourceText: string | null): string | null {
  if (!sourceText) return null;
  const m = sourceText.trim().match(/^([0-9a-f]{40})$/i);
  return m?.[1] ?? null;
}

function parseTizenSettingsManifestSha256(readmeText: string | null): string | null {
  if (!readmeText) return null;
  const m = readmeText.match(/SHA-256\s+(?:is\s+)?`([0-9a-f]{64})`/i);
  return m?.[1]?.toLowerCase() ?? null;
}

function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map((v) => canonicalJson(v)).join(",")}]`;
  }
  if (value !== null && typeof value === "object") {
    const obj = value as Record<string, unknown>;
    const keys = Object.keys(obj).sort();
    return `{${keys.map((k) => `${JSON.stringify(k)}:${canonicalJson(obj[k])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

function logServerCommits(
  serverRepo: string,
  fromSha: string | null,
  toSha: string,
  paths: readonly string[]
): string[] {
  if (!fromSha || fromSha === toSha || !hasGitCommit(serverRepo, fromSha)) {
    return [];
  }
  try {
    const out = runGit(serverRepo, [
      "log",
      "--oneline",
      "-n",
      "25",
      `${fromSha}..${toSha}`,
      "--",
      ...paths,
    ]).trim();
    return out ? out.split("\n") : [];
  } catch {
    return [];
  }
}

function inspectAllDrift(cfg: SiloContractSyncConfig, targetRef?: string): {
  siloServerRepo: string;
  augerTvosRepo: string;
  augerTizenRepo: string;
  targetSha: string;
  shortTargetSha: string;
  tvos: {
    drifted: boolean;
    pinnedSha: string | null;
    secondaryPinnedSha: string | null;
    changedFiles: string[];
    settingsChangedFiles: string[];
    commits: string[];
  };
  tizen: {
    drifted: boolean;
    pinnedSha: string | null;
    secondaryPinnedSha: string | null;
    changedFiles: string[];
    settingsChangedFiles: string[];
    commits: string[];
  };
} {
  runGit(cfg.siloServerRepo, ["fetch", cfg.siloServerRemote, cfg.siloServerBranch]);
  runGit(cfg.augerTvosRepo, ["fetch", "origin", "main"]);
  runGit(cfg.augerTizenRepo, ["fetch", "origin", "main"]);

  const defaultRef = `${cfg.siloServerRemote}/${cfg.siloServerBranch}`;
  const resolvedRef = targetRef && targetRef.trim() !== "" ? targetRef.trim() : defaultRef;
  const targetSha = runGit(cfg.siloServerRepo, ["rev-parse", `${resolvedRef}^{commit}`]).trim();

  const serverApiFixtures = listTreeBlobs(cfg.siloServerRepo, targetSha, "contracts/api/v2/fixtures");
  const serverApiSchema = listTreeBlobs(cfg.siloServerRepo, targetSha, "contracts/api/v2/fixtures.schema.json");
  const serverDiagBlobs = listTreeBlobs(cfg.siloServerRepo, targetSha, "docs/design/schemas/client-diagnostics/v1");
  const serverSettingsBlobs = listTreeBlobs(cfg.siloServerRepo, targetSha, "contracts/settings/v1");

  // --- Auger-tvOS drift ---
  const tvosApiPin = parseTvosApiPin(tryGitShow(cfg.augerTvosRepo, "origin/main:iosApp/Tests/Fixtures/APIv2/SOURCE"));
  const tvosSettingsPin = parseTvosSettingsPin(
    tryGitShow(cfg.augerTvosRepo, "origin/main:iosApp/Tests/Fixtures/SettingsContract/SOURCE")
  );
  const tvosSyncScript = tryGitShow(cfg.augerTvosRepo, "origin/main:scripts/sync-apiv2-fixtures.sh");
  const tvosSelectedNames = new Set(parseBashArray(tvosSyncScript, "SELECTED"));
  const tvosAuthored = new Set(parseBashArray(tvosSyncScript, "AUTHORED").map((n) => `${n}.json`));

  const tvosChangedFiles: string[] = [];
  const tvosApiBlobs = listTreeBlobs(cfg.augerTvosRepo, "origin/main", "iosApp/Tests/Fixtures/APIv2");
  const tvosCheckedFixtures = new Set<string>();

  for (const name of tvosSelectedNames) {
    const rel = `${name}.json`;
    tvosCheckedFixtures.add(rel);
    const clientBlob = tvosApiBlobs.get(rel);
    const srvBlob = serverApiFixtures.get(rel);
    if (!srvBlob) {
      tvosChangedFiles.push(`D\tcontracts/api/v2/fixtures/${rel}`);
    } else if (!clientBlob) {
      tvosChangedFiles.push(`A\tcontracts/api/v2/fixtures/${rel} (missing in client)`);
    } else if (srvBlob !== clientBlob) {
      tvosChangedFiles.push(`M\tcontracts/api/v2/fixtures/${rel}`);
    }
  }

  const expectedSchemaBlob = serverApiSchema.get("contracts/api/v2/fixtures.schema.json");
  const clientSchemaBlob = tvosApiBlobs.get("fixtures.schema.json");
  if (expectedSchemaBlob && !clientSchemaBlob) {
    tvosChangedFiles.push("A\tcontracts/api/v2/fixtures.schema.json (missing in client)");
  } else if (expectedSchemaBlob && expectedSchemaBlob !== clientSchemaBlob) {
    tvosChangedFiles.push("M\tcontracts/api/v2/fixtures.schema.json");
  } else if (!expectedSchemaBlob && clientSchemaBlob) {
    tvosChangedFiles.push("D\tcontracts/api/v2/fixtures.schema.json");
  }

  for (const [rel, clientBlob] of tvosApiBlobs.entries()) {
    if (rel === "SOURCE" || rel === "index.json" || rel === "fixtures.schema.json") continue;
    if (tvosCheckedFixtures.has(rel)) continue;
    if (tvosAuthored.has(rel)) {
      if (serverApiFixtures.has(rel)) {
        tvosChangedFiles.push(`PROMOTE\tcontracts/api/v2/fixtures/${rel} (was client-authored, now published)`);
      }
      continue;
    }
    const srvBlob = serverApiFixtures.get(rel);
    if (!srvBlob) {
      tvosChangedFiles.push(`D\tcontracts/api/v2/fixtures/${rel}`);
    } else if (srvBlob !== clientBlob) {
      tvosChangedFiles.push(`M\tcontracts/api/v2/fixtures/${rel}`);
    }
  }

  const serverIndexText = tryGitShow(cfg.siloServerRepo, `${targetSha}:contracts/api/v2/fixtures/index.json`);
  const tvosIndexText = tryGitShow(cfg.augerTvosRepo, "origin/main:iosApp/Tests/Fixtures/APIv2/index.json");
  if (serverIndexText && tvosSelectedNames.size > 0) {
    if (!tvosIndexText) {
      tvosChangedFiles.push("A\tcontracts/api/v2/fixtures/index.json (missing in client)");
    } else {
      try {
        const srvIndex = JSON.parse(serverIndexText) as { fixtures?: Array<{ name?: string }> };
        const clientIndex = JSON.parse(tvosIndexText) as { fixtures?: Array<{ name?: string }> };
        const expectedFiltered = {
          fixtures: (srvIndex.fixtures ?? []).filter(
            (entry) => typeof entry.name === "string" && tvosSelectedNames.has(entry.name)
          ),
        };
        if (canonicalJson(expectedFiltered) !== canonicalJson(clientIndex)) {
          tvosChangedFiles.push("M\tcontracts/api/v2/fixtures/index.json (selected entries changed)");
        }
      } catch {
        tvosChangedFiles.push("M\tcontracts/api/v2/fixtures/index.json (unable to parse)");
      }
    }
  }

  const tvosDiagBlobs = listTreeBlobs(cfg.augerTvosRepo, "origin/main", "iosApp/Tests/Fixtures/DiagnosticsContract");
  for (const [rel, srvBlob] of serverDiagBlobs.entries()) {
    const clientBlob = tvosDiagBlobs.get(rel);
    if (!clientBlob) {
      tvosChangedFiles.push(`A\tdocs/design/schemas/client-diagnostics/v1/${rel}`);
    } else if (clientBlob !== srvBlob) {
      tvosChangedFiles.push(`M\tdocs/design/schemas/client-diagnostics/v1/${rel}`);
    }
  }
  for (const rel of tvosDiagBlobs.keys()) {
    if (rel === "SOURCE" || rel === "README.md") continue;
    if (!serverDiagBlobs.has(rel)) {
      tvosChangedFiles.push(`D\tdocs/design/schemas/client-diagnostics/v1/${rel}`);
    }
  }

  const tvosSettingsChanged: string[] = [];
  const tvosSettingsBlobs = listTreeBlobs(cfg.augerTvosRepo, "origin/main", "iosApp/Tests/Fixtures/SettingsContract");
  for (const name of ["manifest.json", "conformance.json"]) {
    const srvBlob = serverSettingsBlobs.get(name);
    const clientBlob = tvosSettingsBlobs.get(name);
    if (srvBlob && !clientBlob) {
      tvosSettingsChanged.push(`A\tcontracts/settings/v1/${name} (missing in client)`);
    } else if (srvBlob && srvBlob !== clientBlob) {
      tvosSettingsChanged.push(`M\tcontracts/settings/v1/${name}`);
    } else if (!srvBlob && clientBlob) {
      tvosSettingsChanged.push(`D\tcontracts/settings/v1/${name}`);
    }
  }

  tvosChangedFiles.sort();
  tvosSettingsChanged.sort();

  const tvosCommits = [
    ...new Set([
      ...logServerCommits(cfg.siloServerRepo, tvosApiPin, targetSha, TVOS_APIV2_PATHS),
      ...logServerCommits(cfg.siloServerRepo, tvosSettingsPin, targetSha, TVOS_SETTINGS_PATHS),
    ]),
  ];

  // --- Auger-Tizen drift ---
  const tizenPin = parseTizenPin(tryGitShow(cfg.augerTizenRepo, "origin/main:src/contracts/v2/SOURCE"));
  const tizenReadme = tryGitShow(cfg.augerTizenRepo, "origin/main:src/contracts/v2/README.md");
  const tizenSyncScript = tryGitShow(cfg.augerTizenRepo, "origin/main:scripts/sync-apiv2-fixtures.sh");
  const tizenSettingsSha256 = parseTizenSettingsManifestSha256(tizenReadme);
  const tizenSelectedNames = new Set(parseBashArray(tizenSyncScript, "SELECTED"));
  const tizenKept = new Set(parseBashArray(tizenSyncScript, "KEPT").map((n) => `${n}.json`));

  const tizenGeneratedSettingsFiles = new Set(["settings_contract_ok.json", "settings_rows_216.json"]);

  const tizenChangedFiles: string[] = [];
  const tizenSettingsChanged: string[] = [];
  const tizenFixtureBlobs = listTreeBlobs(cfg.augerTizenRepo, "origin/main", "src/contracts/v2/fixtures");
  const tizenCheckedFixtures = new Set<string>();

  for (const name of tizenSelectedNames) {
    const rel = `${name}.json`;
    tizenCheckedFixtures.add(rel);
    const clientBlob = tizenFixtureBlobs.get(rel);
    const srvBlob = serverApiFixtures.get(rel);
    if (!srvBlob) {
      tizenChangedFiles.push(`D\tcontracts/api/v2/fixtures/${rel}`);
    } else if (!clientBlob) {
      tizenChangedFiles.push(`A\tcontracts/api/v2/fixtures/${rel} (missing in client)`);
    } else if (srvBlob !== clientBlob) {
      tizenChangedFiles.push(`M\tcontracts/api/v2/fixtures/${rel}`);
    }
  }

  for (const rel of tizenKept) {
    tizenCheckedFixtures.add(rel);
    const clientBlob = tizenFixtureBlobs.get(rel);
    const srvBlob = serverApiFixtures.get(rel);
    if (!clientBlob) {
      tizenChangedFiles.push(`A\tcontracts/api/v2/fixtures/${rel} (KEPT fixture missing in client)`);
    } else if (srvBlob && srvBlob !== clientBlob) {
      tizenChangedFiles.push(`M\tcontracts/api/v2/fixtures/${rel} (KEPT fixture updated upstream)`);
    }
  }

  for (const [rel, clientBlob] of tizenFixtureBlobs.entries()) {
    if (tizenGeneratedSettingsFiles.has(rel) || tizenCheckedFixtures.has(rel)) continue;
    const srvBlob = serverApiFixtures.get(rel);
    if (!srvBlob) {
      tizenChangedFiles.push(`D\tcontracts/api/v2/fixtures/${rel}`);
    } else if (srvBlob !== clientBlob) {
      tizenChangedFiles.push(`M\tcontracts/api/v2/fixtures/${rel}`);
    }
  }

  try {
    const serverManifestBytes = runGitBuffer(cfg.siloServerRepo, [
      "show",
      `${targetSha}:contracts/settings/v1/manifest.json`,
    ]);
    const currentSha256 = crypto.createHash("sha256").update(serverManifestBytes).digest("hex");
    if (!tizenSettingsSha256) {
      tizenSettingsChanged.push("M\tcontracts/settings/v1/manifest.json (unable to parse documented SHA-256)");
    } else if (currentSha256 !== tizenSettingsSha256) {
      tizenSettingsChanged.push(
        `M\tcontracts/settings/v1/manifest.json (SHA-256 ${tizenSettingsSha256.slice(0, 12)} -> ${currentSha256.slice(0, 12)})`
      );
    }
  } catch {
    // Ignore if server lacks manifest.json at targetSha
  }

  if (tizenPin && tizenPin !== targetSha && hasGitCommit(cfg.siloServerRepo, tizenPin)) {
    try {
      const pv3Out = runGit(cfg.siloServerRepo, [
        "diff",
        "--name-status",
        `${tizenPin}..${targetSha}`,
        "--",
        ...TIZEN_PLAYBACK_SCHEMA_PATHS,
      ]).trim();
      if (pv3Out) {
        for (const line of pv3Out.split("\n")) {
          tizenChangedFiles.push(line);
        }
      }
    } catch {
      // Ignore diff errors when pin is unreachable
    }
  }

  tizenChangedFiles.sort();
  tizenSettingsChanged.sort();

  const tizenCommitPaths = [
    ...tizenChangedFiles
      .map((line) => line.split("\t")[1]?.split(" ")[0])
      .filter((p): p is string => Boolean(p)),
    ...(tizenSettingsChanged.length > 0 ? ["contracts/settings/v1/manifest.json"] : []),
  ];
  const tizenCommits =
    tizenCommitPaths.length > 0 ? logServerCommits(cfg.siloServerRepo, tizenPin, targetSha, tizenCommitPaths) : [];

  return {
    siloServerRepo: cfg.siloServerRepo,
    augerTvosRepo: cfg.augerTvosRepo,
    augerTizenRepo: cfg.augerTizenRepo,
    targetSha,
    shortTargetSha: targetSha.slice(0, 10),
    tvos: {
      drifted: tvosChangedFiles.length > 0 || tvosSettingsChanged.length > 0,
      pinnedSha: tvosApiPin,
      secondaryPinnedSha: tvosSettingsPin,
      changedFiles: tvosChangedFiles.slice(0, 80),
      settingsChangedFiles: tvosSettingsChanged,
      commits: tvosCommits,
    },
    tizen: {
      drifted: tizenChangedFiles.length > 0 || tizenSettingsChanged.length > 0,
      pinnedSha: tizenPin,
      secondaryPinnedSha: null,
      changedFiles: tizenChangedFiles.slice(0, 80),
      settingsChangedFiles: tizenSettingsChanged,
      commits: tizenCommits,
    },
  };
}

function shellQuote(value: string): string {
  return `'${value.replace(/'/g, "'\\''")}'`;
}

function buildTvosBrief(
  siloServerRepo: string,
  targetSha: string,
  shortSha: string,
  drift: {
    pinnedSha: string | null;
    secondaryPinnedSha: string | null;
    changedFiles: readonly string[];
    settingsChangedFiles: readonly string[];
    commits: readonly string[];
  },
  remoteFetch?: { remote: string; branch: string }
): string {
  const branch = `chore/sync-silo-contracts-${shortSha}`;
  const quotedServerRepo = shellQuote(siloServerRepo);
  const fetchStep = remoteFetch
    ? [
        `3. Ensure commit ${targetSha} exists in the server checkout without changing its working tree or checked-out branch:`,
        `   git -C ${quotedServerRepo} cat-file -e ${targetSha}^{commit} || git -C ${quotedServerRepo} fetch ${shellQuote(remoteFetch.remote)} ${shellQuote(remoteFetch.branch)}`,
        `4. If APIv2 or DiagnosticsContract changed, run:`,
      ]
    : [`3. If APIv2 or DiagnosticsContract changed, run:`];
  return [
    `Sync Auger-tvOS vendored Silo Server contract fixtures to silo-server commit ${targetSha} (${shortSha}).`,
    ``,
    `Context:`,
    `- Server checkout (READ-ONLY working tree — never edit files or checkout branches in it): ${siloServerRepo}`,
    `- Current APIv2/Diagnostics pin: ${drift.pinnedSha ?? "unknown"}`,
    `- Current SettingsContract pin: ${drift.secondaryPinnedSha ?? "unknown"}`,
    `- Consumed APIv2/Diagnostics changed files (${drift.changedFiles.length}):`,
    ...drift.changedFiles.slice(0, 35).map((f) => `  - ${f}`),
    `- SettingsContract changed files (${drift.settingsChangedFiles.length}):`,
    ...drift.settingsChangedFiles.slice(0, 20).map((f) => `  - ${f}`),
    ...(drift.commits.length > 0
      ? [`- Relevant server commits:`, ...drift.commits.slice(0, 20).map((c) => `  - ${c}`)]
      : []),
    ``,
    `Instructions:`,
    `1. Read AGENTS.md in this repo first and follow every convention (Conventional Commits, no draft PRs, no AI attribution).`,
    `2. Retry/idempotency check FIRST: inspect \`gh pr list --head ${branch} --state open\` and \`git ls-remote --heads origin ${branch}\`.`,
    `   - If an open PR for \`${branch}\` already exists from a prior interrupted attempt and already reflects ${targetSha} with passing tests, verify it and return status "pr_opened" with that PR URL instead of failing or opening a duplicate.`,
    `   - If the remote branch exists without a PR or is incomplete, fetch/check it out and finish the sync on it.`,
    ...fetchStep,
    `   SILO_SERVER_REPO=${quotedServerRepo} scripts/sync-apiv2-fixtures.sh ${targetSha}`,
    `   If the script refuses because an AUTHORED fixture is now published by the server, move that fixture from AUTHORED to SELECTED in scripts/sync-apiv2-fixtures.sh and re-run.`,
    `5. If SettingsContract changed, re-vendor manifest.json and conformance.json with \`git -C ${quotedServerRepo} show ${targetSha}:contracts/settings/v1/<file>\`, update iosApp/Tests/Fixtures/SettingsContract/SOURCE, and regenerate iosApp/iosApp/Networking/SettingKeys.generated.swift using the server's cmd/settingsgen at ${targetSha}.`,
    `6. Regenerate the Xcode project (\`cd iosApp && xcodegen generate\`) and run unit tests (\`scripts/apple-test.sh Auger\`) to verify fixture/settings conformance.`,
    `7. If tests pass and there are real changes: commit cleanly on \`${branch}\`, push, and open (or update) a ready-for-review PR titled "chore(contracts): sync silo-server contracts to ${shortSha}".`,
    `8. If tests fail because of breaking contract changes that require non-trivial Swift decoder or UI work: do NOT force hacks or push broken code. Return status "blocked" with exact failing tests and contract diffs.`,
  ].join("\n");
}

function buildTizenBrief(
  siloServerRepo: string,
  targetSha: string,
  shortSha: string,
  drift: {
    pinnedSha: string | null;
    changedFiles: readonly string[];
    settingsChangedFiles: readonly string[];
    commits: readonly string[];
  },
  remoteFetch?: { remote: string; branch: string }
): string {
  const branch = `chore/sync-silo-contracts-${shortSha}`;
  const quotedServerRepo = shellQuote(siloServerRepo);
  const fetchStep = remoteFetch
    ? [
        `3. Ensure commit ${targetSha} exists in the server checkout without changing its working tree or checked-out branch:`,
        `   git -C ${quotedServerRepo} cat-file -e ${targetSha}^{commit} || git -C ${quotedServerRepo} fetch ${shellQuote(remoteFetch.remote)} ${shellQuote(remoteFetch.branch)}`,
        `4. Run the repo's vendoring script (which re-vendors SELECTED fixtures, regenerates settings_contract_ok.json and settings_rows_216.json from contracts/settings/v1/manifest.json, preserves KEPT entries, and rewrites src/contracts/v2/SOURCE):`,
      ]
    : [
        `3. Run the repo's vendoring script (which re-vendors SELECTED fixtures, regenerates settings_contract_ok.json and settings_rows_216.json from contracts/settings/v1/manifest.json, preserves KEPT entries, and rewrites src/contracts/v2/SOURCE):`,
      ];
  return [
    `Sync Auger-Tizen vendored Silo Server /api/v2 contracts to silo-server commit ${targetSha} (${shortSha}).`,
    ``,
    `Context:`,
    `- Server checkout (READ-ONLY working tree — never edit files or checkout branches in it): ${siloServerRepo}`,
    `- Current src/contracts/v2/SOURCE pin: ${drift.pinnedSha ?? "unknown"}`,
    `- Consumed fixture/playback schema changes (${drift.changedFiles.length}):`,
    ...drift.changedFiles.slice(0, 35).map((f) => `  - ${f}`),
    `- Settings manifest changes (${drift.settingsChangedFiles.length}):`,
    ...drift.settingsChangedFiles.slice(0, 10).map((f) => `  - ${f}`),
    ...(drift.commits.length > 0
      ? [`- Relevant server commits:`, ...drift.commits.slice(0, 20).map((c) => `  - ${c}`)]
      : []),
    ``,
    `Instructions:`,
    `1. Read AGENTS.md and src/contracts/v2/README.md first and follow every rule (never touch silo-server working tree, no draft PRs, no AI attribution, run \`gitleaks protect --staged\` before commit).`,
    `2. Retry/idempotency check FIRST: inspect \`gh pr list --head ${branch} --state open\` and \`git ls-remote --heads origin ${branch}\`.`,
    `   - If an open PR for \`${branch}\` already exists from a prior interrupted attempt and already reflects ${targetSha} with passing tests, verify it and return status "pr_opened" with that PR URL instead of failing or opening a duplicate.`,
    `   - If the remote branch exists without a PR or is incomplete, fetch/check it out and finish the sync on it.`,
    ...fetchStep,
    `   SILO_SERVER_REPO=${quotedServerRepo} scripts/sync-apiv2-fixtures.sh ${targetSha}`,
    `   If a KEPT fixture is now published at ${targetSha} and README.md instructs promoting it into SELECTED, follow README.md.`,
    `5. Update the Settings manifest revision and SHA-256 in src/contracts/v2/README.md if the script prints new values, and re-check the three audio-ordinal server files listed in README.md (internal/catalog/detail.go, internal/apiv2/catalog_items.go, internal/api/handlers/playback_v3.go) at ${targetSha}.`,
    `6. Run \`npm run typecheck\`, \`npm run test:native\`, and \`bash scripts/sync-apiv2-fixtures.test.sh\`.`,
    `7. If everything passes and there are real changes: verify \`gitleaks protect --staged\`, commit cleanly on \`${branch}\`, push, and open (or update) a ready-for-review PR titled "chore(contracts): sync silo-server contracts to ${shortSha}".`,
    `8. If contract changes break existing decoders or need new client UI/behavior: do NOT force hacks. Return status "blocked" with exact contract diffs and failing tests.`,
  ].join("\n");
}

function inspectAllDriftWithRouting(cfg: SiloContractSyncConfig, targetRef?: string) {
  const base = inspectAllDrift(cfg, targetRef);
  return {
    ...base,
    siloServerRemote: cfg.siloServerRemote,
    siloServerBranch: cfg.siloServerBranch,
    tvosEnvironmentId: cfg.tvosEnvironmentId,
    tvosProject: cfg.tvosProject ?? base.augerTvosRepo,
    tvosServerRepo: cfg.tvosServerRepo ?? base.siloServerRepo,
    tizenEnvironmentId: cfg.tizenEnvironmentId,
    tizenProject: cfg.tizenProject ?? base.augerTizenRepo,
    tizenServerRepo: cfg.tizenServerRepo ?? base.siloServerRepo,
  };
}

// Retain v4 for unfinished runs started prior to durable cross-host routing.
const siloContractSyncWorkflowV4 = workflow(
  "silo-contract-sync",
  {
    version: 4,
    payload: SyncInputSchema,
    asks: { contractSync: "Sync Silo server contracts" },
    concurrency: 1,
  },
  Effect.fn(function* (input) {
    yield* tags(["silo", "contracts", "auger"]);

    const drift = yield* step(
      "inspect-drift",
      {
        returns: DriftReportSchema,
        retry: { times: 2, schedule: Schedule.exponential("5 seconds") },
      },
      Effect.sync(() => inspectAllDrift(requireConfig(), input.targetRef))
    );

    yield* title(`Silo contract sync → ${drift.shortTargetSha}`);

    const requestedSet = new Set(input.clients ?? ["tvos", "tizen"]);
    const tvosEligible = requestedSet.has("tvos") && drift.tvos.drifted;
    const tizenEligible = requestedSet.has("tizen") && drift.tizen.drifted;

    if (!tvosEligible && !tizenEligible) {
      yield* step(
        "record-clean-cursors",
        { returns: Schema.Void },
        store.transaction(
          Effect.gen(function* () {
            if (requestedSet.has("tvos") && !drift.tvos.drifted) {
              yield* tvosHandledShaEntry.set(drift.targetSha);
            }
            if (requestedSet.has("tizen") && !drift.tizen.drifted) {
              yield* tizenHandledShaEntry.set(drift.targetSha);
            }
          })
        )
      );
      return yield* skip(`no contract changes for selected clients at ${drift.shortTargetSha}`);
    }

    let runTvos = tvosEligible;
    let runTizen = tizenEligible;

    if (input.skipApproval === false) {
      const choices: string[] =
        tvosEligible && tizenEligible
          ? ["sync-both", "sync-tvos-only", "sync-tizen-only", "skip"]
          : tvosEligible
            ? ["sync-tvos-only", "skip"]
            : ["sync-tizen-only", "skip"];

      const tvosCount = drift.tvos.changedFiles.length + drift.tvos.settingsChangedFiles.length;
      const tizenCount = drift.tizen.changedFiles.length + drift.tizen.settingsChangedFiles.length;

      const answer = yield* ask("approve-sync", {
        kind: "contractSync",
        title: `Silo Server contract changes at ${drift.shortTargetSha} (tvOS: ${tvosCount} files, Tizen: ${tizenCount} files)`,
        choices,
        timeout: "2 days",
        data: {
          targetSha: drift.targetSha,
          tvos: drift.tvos,
          tizen: drift.tizen,
        },
      });

      if (Option.isNone(answer)) {
        return yield* stop("contract sync approval timed out");
      }

      const choice = answer.value.choice;
      if (choice === "skip") {
        yield* step(
          "record-skipped-cursors",
          { returns: Schema.Void },
          store.transaction(
            Effect.gen(function* () {
              if (tvosEligible) yield* tvosHandledShaEntry.set(drift.targetSha);
              if (tizenEligible) yield* tizenHandledShaEntry.set(drift.targetSha);
            })
          )
        );
        return yield* stop(`contract sync skipped for ${drift.shortTargetSha}`);
      }
      if (choice === "sync-tvos-only") {
        runTvos = true;
        runTizen = false;
      } else if (choice === "sync-tizen-only") {
        runTvos = false;
        runTizen = true;
      }
    }

    type ClientOutcome =
      | {
          outcome: "done";
          value: {
            client: "tvos" | "tizen";
            status: "pr_opened" | "no_changes" | "blocked";
            branch: string | null;
            prUrl: string | null;
            issueUrl: string | null;
            testsRun: string;
            summary: string;
          };
          thread: string;
        }
      | { outcome: "failed"; reason: string; thread?: string };

    const jobSpecs: Array<{ client: "tvos" | "tizen"; run: Effect.Effect<ClientOutcome, never, never> }> = [];

    if (runTvos) {
      jobSpecs.push({
        client: "tvos",
        run: agent.try("sync-tvos", {
          project: drift.augerTvosRepo,
          title: `Sync Auger-tvOS contracts → ${drift.shortTargetSha}`,
          workspace: { type: "worktree", baseRef: "origin/main", startFromOrigin: true },
          timeout: "45 minutes",
          returns: ClientSyncResultSchema,
          brief: buildTvosBrief(drift.siloServerRepo, drift.targetSha, drift.shortTargetSha, drift.tvos),
        }) as unknown as Effect.Effect<ClientOutcome, never, never>,
      });
    }

    if (runTizen) {
      jobSpecs.push({
        client: "tizen",
        run: agent.try("sync-tizen", {
          project: drift.augerTizenRepo,
          title: `Sync Auger-Tizen contracts → ${drift.shortTargetSha}`,
          workspace: { type: "worktree", baseRef: "origin/main", startFromOrigin: true },
          timeout: "45 minutes",
          returns: ClientSyncResultSchema,
          brief: buildTizenBrief(drift.siloServerRepo, drift.targetSha, drift.shortTargetSha, drift.tizen),
        }) as unknown as Effect.Effect<ClientOutcome, never, never>,
      });
    }

    const rawOutcomes = yield* Effect.all(
      jobSpecs.map((j) => j.run),
      { concurrency: 2 }
    );

    const markTvosHandled = jobSpecs.some((spec, idx) => {
      if (spec.client !== "tvos") return false;
      const out = rawOutcomes[idx];
      return out?.outcome === "done" && (out.value.status === "pr_opened" || out.value.status === "no_changes");
    });
    const markTizenHandled = jobSpecs.some((spec, idx) => {
      if (spec.client !== "tizen") return false;
      const out = rawOutcomes[idx];
      return out?.outcome === "done" && (out.value.status === "pr_opened" || out.value.status === "no_changes");
    });

    if (markTvosHandled || markTizenHandled) {
      yield* step(
        "record-handled-cursors",
        { returns: Schema.Void },
        store.transaction(
          Effect.gen(function* () {
            if (markTvosHandled) yield* tvosHandledShaEntry.set(drift.targetSha);
            if (markTizenHandled) yield* tizenHandledShaEntry.set(drift.targetSha);
          })
        )
      );
    }

    return {
      targetSha: drift.targetSha,
      outcomes: rawOutcomes,
    };
  })
);

const siloContractSyncWorkflow = workflow(
  "silo-contract-sync",
  {
    version: 5,
    payload: SyncInputSchema,
    asks: { contractSync: "Sync Silo server contracts" },
    concurrency: 1,
  },
  Effect.fn(function* (input) {
    yield* tags(["silo", "contracts", "auger"]);

    const drift = yield* step(
      "inspect-drift",
      {
        returns: DriftReportV5Schema,
        retry: { times: 2, schedule: Schedule.exponential("5 seconds") },
      },
      Effect.sync(() => inspectAllDriftWithRouting(requireConfig(), input.targetRef))
    );

    yield* title(`Silo contract sync → ${drift.shortTargetSha}`);

    const requestedSet = new Set(input.clients ?? ["tvos", "tizen"]);
    const tvosEligible = requestedSet.has("tvos") && drift.tvos.drifted;
    const tizenEligible = requestedSet.has("tizen") && drift.tizen.drifted;

    if (!tvosEligible && !tizenEligible) {
      yield* step(
        "record-clean-cursors",
        { returns: Schema.Void },
        store.transaction(
          Effect.gen(function* () {
            if (requestedSet.has("tvos") && !drift.tvos.drifted) {
              yield* tvosHandledShaEntry.set(drift.targetSha);
            }
            if (requestedSet.has("tizen") && !drift.tizen.drifted) {
              yield* tizenHandledShaEntry.set(drift.targetSha);
            }
          })
        )
      );
      return yield* skip(`no contract changes for selected clients at ${drift.shortTargetSha}`);
    }

    let runTvos = tvosEligible;
    let runTizen = tizenEligible;

    if (input.skipApproval === false) {
      const choices: string[] =
        tvosEligible && tizenEligible
          ? ["sync-both", "sync-tvos-only", "sync-tizen-only", "skip"]
          : tvosEligible
            ? ["sync-tvos-only", "skip"]
            : ["sync-tizen-only", "skip"];

      const tvosCount = drift.tvos.changedFiles.length + drift.tvos.settingsChangedFiles.length;
      const tizenCount = drift.tizen.changedFiles.length + drift.tizen.settingsChangedFiles.length;

      const answer = yield* ask("approve-sync", {
        kind: "contractSync",
        title: `Silo Server contract changes at ${drift.shortTargetSha} (tvOS: ${tvosCount} files, Tizen: ${tizenCount} files)`,
        choices,
        timeout: "2 days",
        data: {
          targetSha: drift.targetSha,
          tvos: drift.tvos,
          tizen: drift.tizen,
        },
      });

      if (Option.isNone(answer)) {
        return yield* stop("contract sync approval timed out");
      }

      const choice = answer.value.choice;
      if (choice === "skip") {
        yield* step(
          "record-skipped-cursors",
          { returns: Schema.Void },
          store.transaction(
            Effect.gen(function* () {
              if (tvosEligible) yield* tvosHandledShaEntry.set(drift.targetSha);
              if (tizenEligible) yield* tizenHandledShaEntry.set(drift.targetSha);
            })
          )
        );
        return yield* stop(`contract sync skipped for ${drift.shortTargetSha}`);
      }
      if (choice === "sync-tvos-only") {
        runTvos = true;
        runTizen = false;
      } else if (choice === "sync-tizen-only") {
        runTvos = false;
        runTizen = true;
      }
    }

    type ClientOutcome =
      | {
          outcome: "done";
          value: {
            client: "tvos" | "tizen";
            status: "pr_opened" | "no_changes" | "blocked";
            branch: string | null;
            prUrl: string | null;
            issueUrl: string | null;
            testsRun: string;
            summary: string;
          };
          thread: string;
        }
      | { outcome: "failed"; reason: string; thread?: string };

    const jobSpecs: Array<{ client: "tvos" | "tizen"; run: Effect.Effect<ClientOutcome, never, never> }> = [];

    if (runTvos) {
      jobSpecs.push({
        client: "tvos",
        run: agent.try("sync-tvos", {
          ...(drift.tvosEnvironmentId ? { environment: drift.tvosEnvironmentId } : {}),
          project: drift.tvosProject,
          title: `Sync Auger-tvOS contracts → ${drift.shortTargetSha}`,
          workspace: { type: "worktree", baseRef: "origin/main", startFromOrigin: true },
          timeout: "45 minutes",
          returns: ClientSyncResultSchema,
          brief: buildTvosBrief(
            drift.tvosServerRepo,
            drift.targetSha,
            drift.shortTargetSha,
            drift.tvos,
            drift.tvosEnvironmentId
              ? { remote: drift.siloServerRemote, branch: drift.siloServerBranch }
              : undefined
          ),
        }) as unknown as Effect.Effect<ClientOutcome, never, never>,
      });
    }

    if (runTizen) {
      jobSpecs.push({
        client: "tizen",
        run: agent.try("sync-tizen", {
          ...(drift.tizenEnvironmentId ? { environment: drift.tizenEnvironmentId } : {}),
          project: drift.tizenProject,
          title: `Sync Auger-Tizen contracts → ${drift.shortTargetSha}`,
          workspace: { type: "worktree", baseRef: "origin/main", startFromOrigin: true },
          timeout: "45 minutes",
          returns: ClientSyncResultSchema,
          brief: buildTizenBrief(
            drift.tizenServerRepo,
            drift.targetSha,
            drift.shortTargetSha,
            drift.tizen,
            drift.tizenEnvironmentId
              ? { remote: drift.siloServerRemote, branch: drift.siloServerBranch }
              : undefined
          ),
        }) as unknown as Effect.Effect<ClientOutcome, never, never>,
      });
    }

    const rawOutcomes = yield* Effect.all(
      jobSpecs.map((j) => j.run),
      { concurrency: 2 }
    );

    const markTvosHandled = jobSpecs.some((spec, idx) => {
      if (spec.client !== "tvos") return false;
      const out = rawOutcomes[idx];
      return out?.outcome === "done" && (out.value.status === "pr_opened" || out.value.status === "no_changes");
    });
    const markTizenHandled = jobSpecs.some((spec, idx) => {
      if (spec.client !== "tizen") return false;
      const out = rawOutcomes[idx];
      return out?.outcome === "done" && (out.value.status === "pr_opened" || out.value.status === "no_changes");
    });

    if (markTvosHandled || markTizenHandled) {
      yield* step(
        "record-handled-cursors",
        { returns: Schema.Void },
        store.transaction(
          Effect.gen(function* () {
            if (markTvosHandled) yield* tvosHandledShaEntry.set(drift.targetSha);
            if (markTizenHandled) yield* tizenHandledShaEntry.set(drift.targetSha);
          })
        )
      );
    }

    return {
      targetSha: drift.targetSha,
      outcomes: rawOutcomes,
    };
  })
);

const dailySiloContractSyncWorkflow = workflow(
  "silo-contract-sync-daily",
  {
    version: 4,
    payload: Tick,
    triggers: [daily("09:00")],
    concurrency: 1,
  },
  Effect.fn(function* (tick, run) {
    yield* title(`Silo contract check ${tick.scheduledAt.slice(0, 10)}`);
    yield* tags(["silo", "contracts", "daily"]);

    const check = yield* step(
      "check-daily-drift",
      {
        returns: DailyCheckSchema,
        retry: { times: 2, schedule: Schedule.exponential("5 seconds") },
      },
      Effect.gen(function* () {
        const cfg = loadConfigOptional();
        if (
          !cfg ||
          !fs.existsSync(cfg.siloServerRepo) ||
          !fs.existsSync(cfg.augerTvosRepo) ||
          !fs.existsSync(cfg.augerTizenRepo)
        ) {
          return {
            configured: false,
            targetSha: "",
            handledTvosSha: null,
            handledTizenSha: null,
            shouldRun: false,
            driftedClients: [],
            reason: !cfg
              ? `not configured (missing ${configPath()})`
              : "one or more configured Silo/Auger checkouts are absent on this machine",
          };
        }

        const tvosOpt = yield* tvosHandledShaEntry.get;
        const tizenOpt = yield* tizenHandledShaEntry.get;
        const handledTvosSha = Option.isNone(tvosOpt) ? null : tvosOpt.value;
        const handledTizenSha = Option.isNone(tizenOpt) ? null : tizenOpt.value;

        const drift = inspectAllDrift(cfg);
        const driftedClients: Array<"tvos" | "tizen"> = [];
        if (drift.tvos.drifted && handledTvosSha !== drift.targetSha) {
          driftedClients.push("tvos");
        }
        if (drift.tizen.drifted && handledTizenSha !== drift.targetSha) {
          driftedClients.push("tizen");
        }

        if (driftedClients.length === 0) {
          return {
            configured: true,
            targetSha: drift.targetSha,
            handledTvosSha,
            handledTizenSha,
            shouldRun: false,
            driftedClients,
            reason: `no unhandled client contract drift at ${drift.shortTargetSha}`,
          };
        }

        return {
          configured: true,
          targetSha: drift.targetSha,
          handledTvosSha,
          handledTizenSha,
          shouldRun: true,
          driftedClients,
          reason: `unhandled drift for ${driftedClients.join(", ")} at ${drift.shortTargetSha}`,
        };
      })
    );

    if (!check.configured || !check.shouldRun) {
      return yield* skip(check.reason);
    }

    const started = yield* step(
      "start-sync",
      { returns: Schema.Struct({ runId: Schema.String, targetSha: Schema.String, reused: Schema.Boolean }) },
      Effect.gen(function* () {
        const prefix = `silo-contract-sync-${check.targetSha}/`;
        const existingV5 = yield* runs({ workflow: siloContractSyncWorkflow, keyPrefix: prefix });
        const existingV4 = yield* runs({ workflow: siloContractSyncWorkflowV4, keyPrefix: prefix });
        const active = [...existingV5, ...existingV4].find(
          (r) => r.status === "running" || r.status === "waiting" || r.status === "paused"
        );
        if (active) {
          return { runId: active.id, targetSha: check.targetSha, reused: true };
        }
        const key = `${prefix}${run.id}`;
        const child = yield* start(
          siloContractSyncWorkflow,
          {
            targetRef: check.targetSha,
            clients: check.driftedClients,
            skipApproval: true,
          },
          { key }
        );
        return { runId: child.runId, targetSha: check.targetSha, reused: false };
      })
    );

    return started;
  })
);

export {
  siloContractSyncWorkflow,
  siloContractSyncWorkflowV4,
  dailySiloContractSyncWorkflow,
  parseBashArray,
};
export default siloContractSyncWorkflow;
