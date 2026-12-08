// Invoked with Bun or Node 22+ on the host being measured. Only catalog identifiers leave the host.
import { execFileSync, spawnSync } from "node:child_process";
import { existsSync, lstatSync, readdirSync, readFileSync, readlinkSync, realpathSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const policy = JSON.parse(Buffer.from(process.argv.at(-1), "base64").toString());
const home = homedir();
const expandHome = value => value.replace(/^~(?=\/|$)/, () => home);
const requested = expandHome(policy.workspace);
const cwd = execFileSync("realpath", [requested], { encoding: "utf8" }).replace(/\n$/, "");
const env = { ...process.env, PATH: [join(home, ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin", process.env.PATH].join(":") };

function resolveT3() {
  for (const candidate of [join(home, ".t3/bin/t3"), join(home, ".local/bin/t3")]) {
    if (existsSync(candidate)) return candidate;
  }
  return "t3";
}

const t3 = resolveT3();

function run(args, timeout = 20000, workdir = cwd) {
  const r = spawnSync(args[0], args.slice(1), { cwd: workdir, env, stdio: ["ignore", "pipe", "pipe"], timeout, encoding: "utf8" });
  if (r.error || r.status !== 0) throw Error("command failed");
  return (r.stdout ?? "").trim();
}

function names(entries) {
  if (!Array.isArray(entries)) throw Error("no catalog");
  return entries.filter(row => row?.enabled !== false && !row?.errors?.length).map(row => {
    const name = typeof row === "string" ? row : row?.name;
    if (typeof name !== "string" || !name.trim()) throw Error("invalid catalog entry");
    return name;
  }).sort();
}

function wrongOsPrefix(platform) {
  if (platform === "linux") return "/Users/";
  if (platform === "darwin") return "/home/";
  return null;
}

function inspectHygiene() {
  const wrong = wrongOsPrefix(process.platform);
  const brokenSymlinks = [];
  const wrongOsHomePaths = [];

  const checkLink = (fullPath, label) => {
    let st;
    try { st = lstatSync(fullPath); } catch { return; }
    if (!st.isSymbolicLink()) return;
    const target = readlinkSync(fullPath);
    if (!existsSync(fullPath)) brokenSymlinks.push(`${label} -> ${target}`);
    if (wrong && target.includes(wrong)) wrongOsHomePaths.push(`${label} -> ${target}`);
  };

  const scanDirLinks = (relDir) => {
    const fullDir = join(home, relDir);
    let rootSt;
    try { rootSt = lstatSync(fullDir); } catch { return; }
    if (rootSt.isSymbolicLink()) {
      checkLink(fullDir, relDir);
      return;
    }
    if (!rootSt.isDirectory()) return;
    let entries;
    try { entries = readdirSync(fullDir); } catch { return; }
    for (const entry of entries.sort()) {
      if (entry === ".DS_Store" || entry === ".git" || entry === "node_modules" || entry === "__pycache__") continue;
      const childFull = join(fullDir, entry);
      const childRel = `${relDir}/${entry}`;
      let st;
      try { st = lstatSync(childFull); } catch { continue; }
      if (st.isSymbolicLink()) {
        checkLink(childFull, childRel);
      } else if (st.isDirectory()) {
        scanDirLinks(childRel);
      }
    }
  };

  const defaultDirs = [
    ".agents/skills",
    ".claude/skills",
    ".codex/skills",
    ".gemini/config/skills",
    ".gemini/config/plugins",
    ".cursor/skills",
    ".copilot/skills",
    ".devin/skills",
    ".t3/workflows",
  ];
  const dirs = Array.isArray(policy.hygienePaths) ? policy.hygienePaths : defaultDirs;
  for (const rel of dirs) scanDirLinks(rel);

  const agBase = join(home, ".t3/userdata/providers/antigravity");
  if (existsSync(agBase)) {
    try {
      for (const id of readdirSync(agBase).sort()) {
        if (id.startsWith(".")) continue;
        checkLink(join(agBase, id, "GEMINI.md"), `.t3/userdata/providers/antigravity/${id}/GEMINI.md`);
        checkLink(join(agBase, id, "config/skills"), `.t3/userdata/providers/antigravity/${id}/config/skills`);
        scanDirLinks(`.t3/userdata/providers/antigravity/${id}/config/plugins`);
      }
    } catch { /* ignore unreadable dirs */ }
  }

  for (const relFile of [".claude/CLAUDE.md", ".codex/AGENTS.md", ".gemini/GEMINI.md", ".copilot/copilot-instructions.md"]) {
    checkLink(join(home, relFile), relFile);
  }

  if (wrong) {
    const textFiles = [
      ".claude/plugins/installed_plugins.json",
      ".claude/plugins/known_marketplaces.json",
      ".codex/config.toml",
    ];
    for (const rel of textFiles) {
      const full = join(home, rel);
      if (!existsSync(full)) continue;
      try {
        const text = readFileSync(full, "utf8");
        if (text.includes(wrong)) wrongOsHomePaths.push(`${rel} contains ${wrong}`);
      } catch { /* ignore unreadable */ }
    }
  }

  const skillAttributionViolations = [];
  const attrRe = /\b(?:responding on behalf of|Created with (?:Claude|GPT|Gemini|Codex)|Generated with \[(?:Claude|Codex|ChatGPT|OpenAI|Gemini|Copilot|Cursor|Devin|Antigravity|AI)\b)/ig;
  // Only a negation within the 5-word window immediately before the attribution phrase suppresses it.
  const banPrefixRe = /\b(?:no|not|never|without|don't|ban\w*|forbid\w*|free of|strip|remove|avoid)\b(?:\W+\w+){0,4}\W*$/i;
  const seenSkillFiles = new Set();
  const skillScanDirs = [".agents/skills", ".claude/skills", ".codex/skills", ".gemini/config/skills"];
  for (const relDir of skillScanDirs) {
    const dirPath = join(home, relDir);
    if (!existsSync(dirPath)) continue;
    let entries;
    try {
      entries = readdirSync(dirPath).sort();
    } catch {
      skillAttributionViolations.push(`${relDir} (unreadable)`);
      continue;
    }
    for (const name of entries) {
      if (name.startsWith(".")) continue;
      const skillMd = join(dirPath, name, "SKILL.md");
      if (!existsSync(skillMd)) continue;
      let canonical;
      try {
        canonical = realpathSync(skillMd);
      } catch {
        skillAttributionViolations.push(`${relDir}/${name}/SKILL.md (unreadable)`);
        continue;
      }
      if (seenSkillFiles.has(canonical)) continue;
      seenSkillFiles.add(canonical);
      let rawText;
      try {
        rawText = readFileSync(skillMd, "utf8");
      } catch {
        skillAttributionViolations.push(`${relDir}/${name}/SKILL.md (unreadable)`);
        continue;
      }
      // Strip backtick delimiters while preserving code-formatted banner instructions inside skills.
      const text = rawText.replace(/`/g, "");
      let flagged = false;
      for (const line of text.split(/\r?\n/)) {
        attrRe.lastIndex = 0;
        let m;
        while ((m = attrRe.exec(line)) !== null) {
          const before = line.slice(0, m.index).split(/[.;:!?]/).pop() ?? "";
          if (!banPrefixRe.test(before)) {
            flagged = true;
            break;
          }
        }
        if (flagged) {
          skillAttributionViolations.push(`${name}/SKILL.md`);
          break;
        }
      }
    }
  }

  return {
    brokenSymlinks: brokenSymlinks.sort(),
    wrongOsHomePaths: wrongOsHomePaths.sort(),
    skillAttributionViolations: skillAttributionViolations.sort(),
  };
}

function inspectConfigRepo(spec) {
  const repoPath = expandHome(spec.path);
  const remote = spec.remote || "origin";
  const branch = spec.branch || "main";
  const head = run(["git", "--no-optional-locks", "-C", repoPath, "rev-parse", "HEAD"], 10000, repoPath);
  const currentBranch = run(["git", "--no-optional-locks", "-C", repoPath, "rev-parse", "--abbrev-ref", "HEAD"], 10000, repoPath);
  const trackedStatus = run(["git", "--no-optional-locks", "-C", repoPath, "status", "--porcelain", "--untracked-files=no"], 10000, repoPath);
  let originHead = null;
  try {
    const ls = run(["git", "--no-optional-locks", "-C", repoPath, "ls-remote", remote, `refs/heads/${branch}`], 15000, repoPath);
    if (ls) originHead = ls.split(/\s+/)[0];
  } catch { originHead = null; }
  return { head, branch: currentBranch, dirty: trackedStatus.length > 0, originHead };
}

async function workspaceCatalogs() {
  const address = new URL(JSON.parse(readFileSync(join(home, ".t3/userdata/server-runtime.json"), "utf8")).origin);
  if (!["127.0.0.1", "localhost", "[::1]"].includes(address.hostname)) throw Error("expected loopback");
  const auth = JSON.parse(run([t3, "auth", "session", "issue", "--ttl", "5m", "--scope", "orchestration:read", "--label", "Fleet verification", "--json"]));
  let socket;
  try {
    const url = new URL("/ws?orchestrationProtocol=2", address);
    url.protocol = address.protocol === "https:" ? "wss:" : "ws:";
    socket = new WebSocket(url, { headers: { Authorization: "Bearer " + auth.token } });
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(Error("open timeout")), 5000);
      socket.onopen = () => { clearTimeout(timer); resolve(); };
      socket.onerror = () => { clearTimeout(timer); reject(Error("open failed")); };
    });
    const pending = new Map();
    let sequence = 0;
    socket.onmessage = event => {
      const response = JSON.parse(typeof event.data === "string" ? event.data : Buffer.from(event.data).toString());
      for (const msg of [].concat(response)) {
        if (msg._tag === "Exit") pending.get(String(msg.requestId ?? msg.id))?.(msg.exit);
      }
    };
    function call(tag, payload) {
      const id = String(++sequence);
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => { pending.delete(id); reject(Error("RPC timeout")); }, 25000);
        pending.set(id, result => {
          clearTimeout(timer);
          pending.delete(id);
          if (result._tag === "Success") resolve(result.value);
          else reject(Error("RPC failed"));
        });
        socket.send(JSON.stringify({ _tag: "Request", id, tag, payload, headers: [] }));
      });
    }
    const config = await call("server.getConfig", {});
    const enabled = config.providers.filter(p => p.enabled).map(p => p.instanceId).sort();
    const catalogs = {};
    for (const id of Object.keys(policy.providers).filter(id => enabled.includes(id))) {
      try {
        const refresh = await call("server.refreshProviders", { instanceId: id, cwd, fresh: true, workspaceSnapshotsOnDemand: true });
        const p = refresh.providers.find(x => x.instanceId === id);
        const w = p.workspaceSnapshots?.find(x => x.cwd === cwd);
        const active = (w?.skills ?? []).filter(skill => skill.enabled);
        const labels = active.map(skill => skill.displayName ?? skill.name);
        const signatures = active.map(skill => JSON.stringify([skill.name, skill.displayName ?? skill.name,
          skill.scope ?? "", skill.userInvocable !== false, skill.userInvocationOnly === true]));
        catalogs[id] = { labels, signatures, status: p.status, auth: p.auth?.status, version: p.version ?? null,
          workspace: !!w, skills: names(w?.skills ?? []), commands: names(w?.slashCommands ?? p.slashCommands ?? []) };
      } catch { catalogs[id] = null; }
    }
    return { environmentId: config.environment?.environmentId, hostname: config.hostname, enabled, catalogs };
  } finally {
    socket?.close();
    run([t3, "auth", "session", "revoke", auth.sessionId]);
  }
}

const snapshot = {
  platform: process.platform,
  home,
  workspace: cwd,
  hostname: run(["hostname"]).split(".")[0],
  cli: {},
  native: {},
  composer: {},
};

for (const [id, spec] of Object.entries(policy.providers)) {
  try { snapshot.cli[id] = run(spec.versionCommand).split("\n")[0]; } catch { snapshot.cli[id] = null; }
  if (spec.catalogCommand) {
    try { snapshot.native[id] = names(JSON.parse(run(spec.catalogCommand, 45000))); } catch { snapshot.native[id] = null; }
  }
  if (spec.composerCommand) {
    try { snapshot.composer[id] = JSON.parse(run(spec.composerCommand, 60000)); } catch { snapshot.composer[id] = null; }
  }
}
if (policy.checkHygiene) {
  try { snapshot.hygiene = inspectHygiene(); } catch { snapshot.hygiene = null; }
}
if (policy.configRepo) {
  try { snapshot.configRepo = inspectConfigRepo(policy.configRepo); } catch { snapshot.configRepo = null; }
}
try { snapshot.t3 = await workspaceCatalogs(); } catch { snapshot.t3 = null; }
console.log(JSON.stringify(snapshot));
