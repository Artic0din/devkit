#!/usr/bin/env python3
"""Offline 4-host synthetic verification suite for scripts/fleet-sync and scripts/fleet-native-catalog."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
FLEET_SYNC = REPO_ROOT / "scripts" / "fleet-sync"
NATIVE_CATALOG = REPO_ROOT / "scripts" / "fleet-native-catalog"
CLEANUP_CHECK = REPO_ROOT / "scripts" / "provider-cleanup-check"
MANIFEST_PATH = REPO_ROOT / "config" / "fleet-manifest.json"


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        },
    )
    return res.stdout.strip()


def _make_skill(parent: Path, name: str, body: str = "") -> Path:
    d = parent / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\n---\n# {name}\n{body}\n", encoding="utf-8")
    return d


def _snapshot_tree(root: Path) -> dict[str, tuple[str, object]]:
    """Capture exact paths, types, mtimes (ns), and content/targets for idempotency checks."""
    snap: dict[str, tuple[str, object]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        base = Path(dirpath)
        for name in dirnames + filenames:
            p = base / name
            rel = str(p.relative_to(root))
            st = p.lstat()
            if stat.S_ISLNK(st.st_mode):
                snap[rel] = ("symlink", (os.readlink(p), st.st_mtime_ns))
            elif stat.S_ISDIR(st.st_mode):
                snap[rel] = ("dir", st.st_mtime_ns)
            else:
                snap[rel] = ("file", (p.read_bytes(), st.st_mtime_ns))
    return snap


def _scan_links(home: Path, platform: str) -> tuple[list[str], list[str]]:
    wrong = "/Users/" if platform == "linux" else "/home/"
    broken: list[str] = []
    wrong_os: list[str] = []
    for dirpath, dirnames, filenames in os.walk(home):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            if p.is_symlink():
                target = os.readlink(p)
                if not p.exists():
                    broken.append(f"{p.relative_to(home)} -> {target}")
                if wrong in target:
                    wrong_os.append(f"{p.relative_to(home)} -> {target}")
    return broken, wrong_os


class NativeCatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.cwd = self.root / "repo"
        self.cwd.mkdir()

    def _write_stub(self, name: str, body: str) -> Path:
        p = self.bin_dir / name
        p.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
        p.chmod(0o755)
        return p

    def test_claude_codex_and_antigravity_adapters(self) -> None:
        self._write_stub(
            "claude",
            "import json, sys\n"
            "req = json.loads(sys.stdin.readline())\n"
            "assert req['request']['subtype'] == 'initialize'\n"
            "# Send notification + response in one write to test unbuffered fd reader\n"
            "sys.stdout.write("
            "json.dumps({'type': 'system', 'subtype': 'hook_started'}) + '\\n' + "
            "json.dumps({'type': 'control_response', 'response': {'subtype': 'success', "
            "'response': {'commands': [{'name': 'babysit-pr'}, {'name': 't3-pstack:poteto-mode'}, {'name': 'compact', 'builtin': True}]}}}) + '\\n')\n"
            "sys.stdout.flush()\n",
        )
        self._write_stub(
            "codex",
            "import json, sys\n"
            "for line in sys.stdin:\n"
            "  msg = json.loads(line)\n"
            "  if msg.get('method') == 'initialize':\n"
            "    print(json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': {}}), flush=True)\n"
            "  elif msg.get('method') == 'skills/list':\n"
            "    print(json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': {'data': [{'skills': ["
            "{'name': 'babysit-pr', 'enabled': True}, {'name': 'disabled-one', 'enabled': False}"
            "], 'errors': []}]}}), flush=True)\n"
            "    break\n",
        )
        self._write_stub(
            "agy",
            "import json, sys\n"
            "for line in sys.stdin:\n"
            "  msg = json.loads(line)\n"
            "  if msg.get('method') == 'initialize':\n"
            "    print(json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': {}}), flush=True)\n"
            "  elif msg.get('method') == 'session/new':\n"
            "    sys.stdout.write("
            "json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': {'sessionId': 's1'}}) + '\\n' + "
            "json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {'update': {"
            "'sessionUpdate': 'available_commands_update', 'availableCommands': [{'name': 'babysit-pr'}, {'name': 'goal'}]"
            "}}}) + '\\n')\n"
            "    sys.stdout.flush()\n"
            "    break\n",
        )
        env = {**os.environ, "HOME": str(self.root), "PATH": f"{self.bin_dir}:{os.environ['PATH']}"}
        for provider, expected in [
            ("claude", ["babysit-pr", "t3-pstack:poteto-mode"]),
            ("antigravity", ["babysit-pr"]),
        ]:
            r = subprocess.run(
                [sys.executable, str(NATIVE_CATALOG), provider, "--cwd", str(self.cwd)],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertEqual(json.loads(r.stdout), expected)

        r_codex = subprocess.run(
            [sys.executable, str(NATIVE_CATALOG), "codex", "--cwd", str(self.cwd)],
            capture_output=True, text=True, env=env, check=True,
        )
        rows = json.loads(r_codex.stdout)
        self.assertEqual(
            [x["name"] for x in rows if x.get("enabled") is not False],
            ["babysit-pr"],
        )


class FleetSyncSyntheticTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

        # Bare origin remote with workflows/t3 + AGENTS.MD
        self.origin = self.root / "origin.git"
        subprocess.run(["git", "init", "--bare", "-b", "main", str(self.origin)], capture_output=True, check=True)
        seed = self.root / "seed-repo"
        subprocess.run(["git", "clone", str(self.origin), str(seed)], capture_output=True, check=True)
        (seed / "AGENTS.MD").write_text("# Global Agent Rules v1\n", encoding="utf-8")
        (seed / "workflows" / "t3").mkdir(parents=True)
        (seed / "workflows" / "t3" / "demo-workflow.ts").write_text("export default {};\n", encoding="utf-8")
        (seed / "scripts").mkdir(parents=True)
        shutil.copy2(REPO_ROOT / "scripts" / "t3-workflows", seed / "scripts" / "t3-workflows")
        (seed / "scripts" / "t3-workflows").chmod(0o755)
        _git(seed, "add", "-A")
        _git(seed, "commit", "-m", "initial")
        _git(seed, "push", "-u", "origin", "main")
        self.seed = seed

        # Synthetic source store (simulates canonical max host)
        self.source_root = self.root / "source-max"
        self.source_root.mkdir()
        src_skills = self.source_root / ".agents" / "skills"
        for name in ("babysit-pr", "impeccable", "kodus-review", "xctrace", "swiftui-specialist"):
            _make_skill(src_skills, name, f"source content for {name}")
        (self.source_root / ".agents" / ".skill-lock.json").write_text(
            json.dumps({
                "version": 3,
                "skills": {
                    "babysit-pr": {"source": "t3dotgg/tstack", "commit": "abc123"},
                    "chief-of-staff": {"source": "mattpocock/skills", "commit": "old"},
                    "firecrawl-build": {"source": "firecrawl/skills", "commit": "ghost"},
                },
            }, indent=2) + "\n",
            encoding="utf-8",
        )
        # Synthetic source Antigravity plugins
        for pname in ("i-have-adhd", "i-have-adhd-always", "ponytail", "superpowers"):
            pdir = self.source_root / ".gemini" / "config" / "plugins" / pname
            pdir.mkdir(parents=True)
            (pdir / "plugin.json").write_text(json.dumps({"name": pname}) + "\n", encoding="utf-8")
            if pname == "ponytail":
                _make_skill(pdir / "skills", "ponytail")
            if pname == "i-have-adhd":
                _make_skill(pdir / "skills", "i-have-adhd")
            if pname == "i-have-adhd-always":
                (pdir / "rules").mkdir(parents=True, exist_ok=True)
                os.symlink("../../i-have-adhd/skills/i-have-adhd/SKILL.md", pdir / "rules" / "AGENTS.md")
        ag_pstack = (
            self.source_root
            / ".t3/userdata/providers/antigravity/testhash/config/plugins/t3-pstack"
        )
        ag_pstack.mkdir(parents=True)
        (ag_pstack / "plugin.json").write_text(json.dumps({"name": "t3-pstack"}) + "\n", encoding="utf-8")
        # Synthetic source Codex plugin cache
        for mp, pl, ver in [
            ("t3-pstack", "t3-pstack", "2.10.1"),
            ("ponytail", "ponytail", "5.3.3"),
            ("claude-plugins-official", "superpowers", "7.0.2"),
            ("i-have-adhd", "i-have-adhd", "0.5.0"),
        ]:
            cdir = self.source_root / ".codex/plugins/cache" / mp / pl / ver
            (cdir / ".codex-plugin").mkdir(parents=True)
            (cdir / ".codex-plugin/plugin.json").write_text(json.dumps({"name": pl, "version": ver}) + "\n")

        # Synthetic manifest matching the fixture skills/plugins
        self.manifest = self.root / "fleet-manifest.json"
        self.manifest.write_text(
            json.dumps({
                "schemaVersion": 1,
                "fleet": ["max", "rex", "ace", "docker-box"],
                "sourceHost": "max",
                "localOverlay": "~/.config/devkit/fleet-manifest.local.json",
                "skills": {
                    "crossOs": ["babysit-pr", "impeccable", "kodus-review"],
                    "macosOnly": ["swiftui-specialist", "xctrace"],
                    "removed": ["chief-of-staff", "firecrawl-build", "review", "source-command-seed-tasks-status"],
                    "agentsDirStray": ["synced"],
                    "providerPreserved": {"claude": ["synced"], "codex": [".system"]},
                },
                "providerSkillLinks": {
                    "claude": {"dir": "~/.claude/skills", "relativePrefix": "../../.agents/skills", "alwaysCreate": True},
                    "gemini": {"dir": "~/.gemini/config/skills", "relativePrefix": "../../../.agents/skills", "excludePluginSkills": True, "alwaysCreate": True},
                    "antigravityT3SkillsLink": {"glob": ".t3/userdata/providers/antigravity/*/config/skills", "relativeTarget": "../../../../../../.gemini/config/skills"},
                    "cursor": {"dir": "~/.cursor/skills", "convertAbsoluteHomeLinks": True, "onlyIfParentExists": True},
                },
                "plugins": {
                    "claude": {
                        "marketplaces": {"t3-pstack": "chhoumann/t3-pstack", "ponytail": "DietrichGebert/ponytail"},
                        "installed": ["ponytail@ponytail", "t3-pstack@t3-pstack"],
                    },
                    "codex": {
                        "marketplaces": {
                            "t3-pstack": {"source_type": "git", "source": "https://github.com/chhoumann/t3-pstack.git"},
                            "ponytail": {"source_type": "git", "source": "https://github.com/DietrichGebert/ponytail.git"},
                            "claude-plugins-official": {"source_type": "git", "source": "https://github.com/anthropics/claude-plugins-official.git"},
                            "i-have-adhd": {"source_type": "git", "source": "https://github.com/ayghri/i-have-adhd.git"},
                        },
                        "installed": [
                            "i-have-adhd@i-have-adhd",
                            "ponytail@ponytail",
                            "superpowers@claude-plugins-official",
                            "t3-pstack@t3-pstack",
                        ],
                        "removed": ["mattpocock-skills@mattpocock"],
                    },
                    "antigravity": {
                        "geminiPluginsDir": "~/.gemini/config/plugins",
                        "geminiPlugins": [
                            {"name": "i-have-adhd", "repo": "ayghri/i-have-adhd"},
                            {"name": "i-have-adhd-always", "syncFromSource": True},
                            {"name": "ponytail", "repo": "DietrichGebert/ponytail"},
                            {"name": "superpowers", "repo": "obra/superpowers", "antigravitySessionStartHook": True},
                        ],
                        "t3PluginsGlob": ".t3/userdata/providers/antigravity/*/config/plugins",
                        "t3DirectPlugins": [{"name": "t3-pstack", "repo": "chhoumann/t3-pstack", "subpath": "plugins/pstack"}],
                        "removed": ["mattpocock-skills"],
                    },
                },
                "instructionLinks": [
                    {"link": "~/.claude/CLAUDE.md", "target": "../Metisary/Enviroment/config/AGENTS.MD", "alwaysCreate": True},
                    {"link": "~/.codex/AGENTS.md", "target": "../Metisary/Enviroment/config/AGENTS.MD", "alwaysCreate": True},
                    {"link": "~/.gemini/GEMINI.md", "target": "../Metisary/Enviroment/config/AGENTS.MD", "alwaysCreate": True},
                    {"link": "~/.copilot/copilot-instructions.md", "target": "../Metisary/Enviroment/config/AGENTS.MD", "alwaysCreate": True},
                    {"glob": ".t3/userdata/providers/antigravity/*/GEMINI.md", "target": "../../../../../.gemini/GEMINI.md"},
                ],
                "t3Workflows": {"enabled": True},
                "configRepo": {"path": "~/Metisary/Enviroment/config", "remote": "origin", "branch": "main", "mode": "ff-only"},
            }, indent=2) + "\n",
            encoding="utf-8",
        )

        # Fake claude CLI stub that updates installed_plugins.json + known_marketplaces.json + settings.json
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        claude_stub = self.bin_dir / "claude"
        claude_stub.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, pathlib, sys\n"
            "home = pathlib.Path(os.environ['HOME'])\n"
            "pdir = home / '.claude/plugins'\n"
            "pdir.mkdir(parents=True, exist_ok=True)\n"
            "args = sys.argv[1:]\n"
            "if args[:3] == ['plugin', 'marketplace', 'add']:\n"
            "  repo = args[3]\n"
            "  mp = repo.split('/')[-1]\n"
            "  km_p = pdir / 'known_marketplaces.json'\n"
            "  km = json.loads(km_p.read_text()) if km_p.exists() else {}\n"
            "  km[mp] = {'source': {'source': 'github', 'repo': repo}, 'installLocation': str(pdir / 'marketplaces' / mp)}\n"
            "  km_p.write_text(json.dumps(km, indent=2) + '\\n')\n"
            "elif args[:2] == ['plugin', 'install']:\n"
            "  pid = args[2]\n"
            "  ip_p = pdir / 'installed_plugins.json'\n"
            "  ip = json.loads(ip_p.read_text()) if ip_p.exists() else {'version': 2, 'plugins': {}}\n"
            "  ip['plugins'][pid] = [{'scope': 'user', 'installPath': str(pdir / 'cache' / pid), 'version': '1.0.0'}]\n"
            "  ip_p.write_text(json.dumps(ip, indent=2) + '\\n')\n"
            "  sp = home / '.claude/settings.json'\n"
            "  s = json.loads(sp.read_text()) if sp.exists() else {}\n"
            "  s.setdefault('enabledPlugins', {})[pid] = True\n"
            "  sp.write_text(json.dumps(s, indent=2) + '\\n')\n",
            encoding="utf-8",
        )
        claude_stub.chmod(0o755)

        # Create 4 synthetic hosts (3 darwin, 1 linux)
        self.hosts: dict[str, tuple[Path, str]] = {}
        for name, plat in [("max", "darwin"), ("rex", "darwin"), ("ace", "darwin"), ("docker-box", "linux")]:
            h = self.root / "hosts" / name
            h.mkdir(parents=True)
            cfg = h / "Metisary/Enviroment/config"
            cfg.parent.mkdir(parents=True)
            subprocess.run(["git", "clone", str(self.origin), str(cfg)], capture_output=True, check=True)
            # Sibling folders under ~/Metisary/Enviroment that MUST NEVER be touched
            for sib in ("worktrees", "scratch", "manager"):
                sd = h / "Metisary/Enviroment" / sib
                sd.mkdir(parents=True)
                (sd / "sentinel.txt").write_text(f"untouched-{name}-{sib}\n", encoding="utf-8")
            # T3 antigravity provider dir
            (h / ".t3/userdata/providers/antigravity/testhash/config/plugins").mkdir(parents=True)
            # Provider-preserved claude/skills/synced
            synced = h / ".claude/skills/synced/bucket"
            synced.mkdir(parents=True)
            (synced / "docx.txt").write_text("keep-me\n", encoding="utf-8")
            self.hosts[name] = (h, plat)

        # Inject realistic drift across all 4 hosts
        # 1. max: stray synced in ~/.agents/skills, retired chief-of-staff & review, duplicate dir in ~/.claude/skills, abs link in ~/.cursor/skills
        h_max = self.hosts["max"][0]
        _make_skill(h_max / ".agents/skills", "chief-of-staff")
        _make_skill(h_max / ".agents/skills", "review")
        (h_max / ".agents/skills/synced/bucket").mkdir(parents=True)
        (h_max / ".agents/skills/synced/bucket/junk").write_text("x\n")
        _make_skill(h_max / ".claude/skills", "babysit-pr", "old duplicate dir")
        (h_max / ".cursor/ponytail/skills/ponytail").mkdir(parents=True)
        (h_max / ".cursor/skills").mkdir(parents=True)
        os.symlink(str(h_max / ".cursor/ponytail/skills/ponytail"), h_max / ".cursor/skills/ponytail")
        # 2. ace: retired source-command-seed-tasks-status + broken symlink + duplicate mattpocock-skills plugin
        h_ace = self.hosts["ace"][0]
        _make_skill(h_ace / ".agents/skills", "source-command-seed-tasks-status")
        os.symlink("../../.agents/skills/does-not-exist", h_ace / ".claude/skills/broken-link")
        (h_ace / ".gemini/config/plugins/mattpocock-skills").mkdir(parents=True)
        (h_ace / ".gemini/config/plugins/mattpocock-skills/plugin.json").write_text("{}\n")
        # 3. docker-box (linux): stray macOS-only skill + wrong-OS /Users/... symlink
        h_io = self.hosts["docker-box"][0]
        _make_skill(h_io / ".agents/skills", "xctrace")
        os.symlink("/Users/ryanfoyle/Metisary/Enviroment/config/AGENTS.MD", h_io / ".claude/CLAUDE.md")

        # Advance origin/main by 1 commit so all clean checkouts need fast-forward
        (self.seed / "AGENTS.MD").write_text("# Global Agent Rules v2\n", encoding="utf-8")
        _git(self.seed, "add", "AGENTS.MD")
        _git(self.seed, "commit", "-m", "advance main")
        _git(self.seed, "push", "origin", "main")
        self.origin_head = _git(self.seed, "rev-parse", "HEAD")

    def _run_sync(self, host: str, *extra: str, env_override: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        home, plat = self.hosts[host]
        env = {
            **os.environ,
            "HOME": str(home),
            "PATH": f"{self.bin_dir}:{os.environ['PATH']}",
        }
        if env_override:
            env.update(env_override)
        cmd = [
            sys.executable,
            str(FLEET_SYNC),
            "--manifest", str(self.manifest),
            "--source-root", str(self.source_root),
            "--home", str(home),
            "--platform", plat,
            "--backup-dir", str(home / "Metisary/Enviroment/backups"),
            *extra,
        ]
        return subprocess.run(cmd, capture_output=True, text=True, env=env)

    def test_real_manifest_is_valid_and_has_no_private_skills(self) -> None:
        data = json.loads(MANIFEST_PATH.read_text())
        self.assertEqual(data["schemaVersion"], 1)
        self.assertGreater(len(data["skills"]["crossOs"]), 80)
        self.assertEqual(len(data["skills"]["macosOnly"]), 11)
        firecrawl_active = sorted(s for s in data["skills"]["crossOs"] if s.startswith("firecrawl"))
        self.assertEqual(firecrawl_active, ["firecrawl", "firecrawl-crawl", "firecrawl-scrape", "firecrawl-search"])
        expected_pruned_firecrawl = {
            "firecrawl-agent", "firecrawl-alexandria", "firecrawl-business-contacts",
            "firecrawl-company-directories", "firecrawl-competitive-intel", "firecrawl-dashboard-reporting",
            "firecrawl-deep-research", "firecrawl-demo-walkthrough", "firecrawl-developer-index",
            "firecrawl-download", "firecrawl-fantasy-sports", "firecrawl-interact",
            "firecrawl-job-postings", "firecrawl-knowledge-base", "firecrawl-knowledge-ingest",
            "firecrawl-lead-gen", "firecrawl-lead-research", "firecrawl-map",
            "firecrawl-market-research", "firecrawl-monitor", "firecrawl-parse",
            "firecrawl-qa", "firecrawl-research-index", "firecrawl-research-papers",
            "firecrawl-seo-audit", "firecrawl-shop", "firecrawl-website-design-clone",
            "firecrawl-workflows",
        }
        self.assertTrue(expected_pruned_firecrawl.issubset(set(data["skills"]["removed"])))
        all_names = set(data["skills"]["crossOs"]) | set(data["skills"]["macosOnly"]) | set(data["skills"]["removed"])
        self.assertNotIn("deploy-molt-nas", all_names)
        self.assertNotIn("s95c-tv", all_names)
        self.assertEqual(set(data["skills"]["crossOs"]) & set(data["skills"]["macosOnly"]), set())
        self.assertEqual(set(data["skills"]["crossOs"]) & set(data["skills"]["removed"]), set())

    def test_dry_run_default_writes_nothing(self) -> None:
        home, _ = self.hosts["max"]
        before = _snapshot_tree(home)
        res = self._run_sync("max")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(res.stdout.strip(), "dry-run should report planned actions")
        self.assertEqual(before, _snapshot_tree(home))

    def test_four_host_apply_converges_cross_os_and_is_strictly_idempotent(self) -> None:
        # Make rex's config checkout tracked-dirty to verify safe skip
        h_rex = self.hosts["rex"][0]
        (h_rex / "Metisary/Enviroment/config/AGENTS.MD").write_text("# local dirty edit\n", encoding="utf-8")
        rex_old_head = _git(h_rex / "Metisary/Enviroment/config", "rev-parse", "HEAD")

        for host in ("docker-box", "max", "rex", "ace"):
            res = self._run_sync(host, "--apply")
            self.assertEqual(res.returncode, 0, f"{host} failed:\n{res.stdout}\n{res.stderr}")
            home, plat = self.hosts[host]

            # Gate 1: Zero broken symlinks & zero wrong-OS home paths
            broken, wrong_os = _scan_links(home, plat)
            self.assertEqual(broken, [], f"{host} broken symlinks: {broken}")
            self.assertEqual(wrong_os, [], f"{host} wrong-OS paths: {wrong_os}")

            # Gate 2: Provider links are relative & provider-preserved synced folder untouched
            self.assertEqual(os.readlink(home / ".claude/CLAUDE.md"), "../Metisary/Enviroment/config/AGENTS.MD")
            self.assertEqual(os.readlink(home / ".claude/skills/babysit-pr"), "../../.agents/skills/babysit-pr")
            lock = json.loads((home / ".agents/.skill-lock.json").read_text())
            self.assertEqual(set(lock["skills"]), {"babysit-pr"})
            self.assertTrue((home / ".claude/skills/synced/bucket/docx.txt").is_file())
            self.assertFalse((home / ".agents/skills/synced").exists())
            self.assertFalse((home / ".agents/skills/chief-of-staff").exists())
            self.assertFalse((home / ".agents/skills/source-command-seed-tasks-status").exists())
            self.assertEqual(
                os.readlink(home / ".t3/userdata/providers/antigravity/testhash/config/skills"),
                "../../../../../../.gemini/config/skills",
            )
            self.assertEqual(
                os.readlink(home / ".t3/userdata/providers/antigravity/testhash/GEMINI.md"),
                "../../../../../.gemini/GEMINI.md",
            )
            self.assertTrue((home / ".t3/workflows/demo-workflow.ts").is_symlink())

            # Gate 3: macOS-only skill scoping
            if plat == "linux":
                self.assertFalse((home / ".agents/skills/xctrace").exists())
                self.assertFalse((home / ".claude/skills/xctrace").exists())
            else:
                self.assertTrue((home / ".agents/skills/xctrace/SKILL.md").is_file())
                self.assertEqual(os.readlink(home / ".claude/skills/xctrace"), "../../.agents/skills/xctrace")

            # Gate 4: Sibling dirs under ~/Metisary/Enviroment untouched
            for sib in ("worktrees", "scratch", "manager"):
                self.assertEqual(
                    (home / "Metisary/Enviroment" / sib / "sentinel.txt").read_text(),
                    f"untouched-{host}-{sib}\n",
                )

            # Gate 5: config repo fast-forward vs dirty skip
            if host == "rex":
                self.assertEqual(_git(home / "Metisary/Enviroment/config", "rev-parse", "HEAD"), rex_old_head)
                self.assertEqual((home / "Metisary/Enviroment/config/AGENTS.MD").read_text(), "# local dirty edit\n")
                self.assertIn("dirty", (res.stdout + res.stderr).lower())
            else:
                self.assertEqual(_git(home / "Metisary/Enviroment/config", "rev-parse", "HEAD"), self.origin_head)

        # Gate 4b: Verified pre-change backup archive exists on hosts with deletions
        for host in ("max", "ace", "docker-box"):
            bdir = self.hosts[host][0] / "Metisary/Enviroment/backups"
            archives = list(bdir.glob("fleet-sync-*.tar.gz"))
            self.assertTrue(archives, f"{host} missing pre-change backup archive")
            with tarfile.open(archives[0], "r:gz") as tf:
                self.assertTrue(tf.getnames(), f"{host} backup archive is empty")

        # Gate 6: Second --apply is strictly idempotent (0 diffs, 0 writes, 0 new backups)
        time.sleep(0.05)
        for host in ("docker-box", "max", "ace"):
            home, _ = self.hosts[host]
            before = _snapshot_tree(home)
            res2 = self._run_sync(host, "--apply")
            self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)
            self.assertEqual(res2.stdout.strip(), "", f"{host} 2nd --apply should produce 0 diffs: {res2.stdout}")
            self.assertEqual(before, _snapshot_tree(home), f"{host} 2nd --apply modified filesystem")

    def test_preflight_failure_aborts_before_any_deletion(self) -> None:
        bad_check = self.bin_dir / "fail-preflight"
        bad_check.write_text("#!/bin/sh\necho 'simulated preflight failure' >&2\nexit 1\n", encoding="utf-8")
        bad_check.chmod(0o755)
        h_max = self.hosts["max"][0]
        res = self._run_sync("max", "--apply", env_override={"FLEET_SYNC_CLEANUP_CHECK": str(bad_check)})
        self.assertNotEqual(res.returncode, 0)
        # Nothing deleted!
        self.assertTrue((h_max / ".agents/skills/chief-of-staff/SKILL.md").is_file())
        self.assertTrue((h_max / ".agents/skills/review/SKILL.md").is_file())

    def test_replacing_drifted_skill_and_symlinked_dir_require_preflight_backup(self) -> None:
        h_io = self.hosts["docker-box"][0]
        # Drifted existing skill directory + retired skill dir containing an internal symlink
        _make_skill(h_io / ".agents/skills", "babysit-pr", "old drifted content")
        ret = _make_skill(h_io / ".agents/skills", "chief-of-staff", "retired content")
        os.symlink("SKILL.md", ret / "alias.md")
        bad_check = self.bin_dir / "fail-preflight2"
        bad_check.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        bad_check.chmod(0o755)
        res_fail = self._run_sync("docker-box", "--apply", env_override={"FLEET_SYNC_CLEANUP_CHECK": str(bad_check)})
        self.assertNotEqual(res_fail.returncode, 0)
        self.assertIn("old drifted content", (h_io / ".agents/skills/babysit-pr/SKILL.md").read_text())
        self.assertTrue((ret / "SKILL.md").is_file())

        # With real provider-cleanup-check, both backup and apply succeed
        res_ok = self._run_sync("docker-box", "--apply")
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        self.assertIn("source content for babysit-pr", (h_io / ".agents/skills/babysit-pr/SKILL.md").read_text())
        self.assertFalse(ret.exists())
        archives = list((h_io / "Metisary/Enviroment/backups").glob("fleet-sync-*.tar.gz"))
        self.assertTrue(archives)
        with tarfile.open(archives[0], "r:gz") as tf:
            names = tf.getnames()
            self.assertIn(".agents/skills/babysit-pr/SKILL.md", names)
            self.assertIn(".agents/skills/chief-of-staff/SKILL.md", names)

    def test_directory_symlink_and_empty_dir_backup_and_digest_drift(self) -> None:
        h_io = self.hosts["docker-box"][0]
        # Retired skill containing a directory symlink and an empty dir (no regular files)
        ret_dir = h_io / ".agents/skills/chief-of-staff"
        (ret_dir / "empty-sub").mkdir(parents=True)
        os.symlink("empty-sub", ret_dir / "dir-link")
        # Existing synced skill with an extra empty directory to test digest drift detection
        _make_skill(h_io / ".agents/skills", "babysit-pr", "source content for babysit-pr")
        (h_io / ".agents/skills/babysit-pr/extra-empty").mkdir()

        res = self._run_sync("docker-box", "--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertFalse(ret_dir.exists())
        self.assertFalse((h_io / ".agents/skills/babysit-pr/extra-empty").exists())
        archives = list((h_io / "Metisary/Enviroment/backups").glob("fleet-sync-*.tar.gz"))
        self.assertTrue(archives)
        with tarfile.open(archives[0], "r:gz") as tf:
            members = {str(Path(m.name)): m for m in tf.getmembers()}
            self.assertIn(".agents/skills/chief-of-staff/empty-sub", members)
            self.assertIn(".agents/skills/chief-of-staff/dir-link", members)
            self.assertTrue(members[".agents/skills/chief-of-staff/dir-link"].issym())
            self.assertEqual(members[".agents/skills/chief-of-staff/dir-link"].linkname, "empty-sub")

    def test_ssh_tar_strips_appledouble_and_second_apply_is_idempotent(self) -> None:
        # Stub ssh so fleet-sync runs the real SSH digest + tar streaming path against self.source_root
        # Inject an AppleDouble ._SKILL.md member into the tar stream to verify stripping & idempotency.
        ssh_stub = self.bin_dir / "ssh"
        ssh_stub.write_text(
            "#!/usr/bin/env python3\n"
            "import io, os, pathlib, subprocess, sys, tarfile\n"
            "src = pathlib.Path(os.environ['FAKE_SRC_ROOT'])\n"
            "remote_cmd = sys.argv[-1]\n"
            "if remote_cmd == 'python3 -':\n"
            "  r = subprocess.run([sys.executable, '-'], input=sys.stdin.read(), text=True, env={**os.environ, 'HOME': str(src)})\n"
            "  sys.exit(r.returncode)\n"
            "assert 'COPYFILE_DISABLE=1' in remote_cmd, remote_cmd\n"
            "import shlex\n"
            "parts = shlex.split(remote_cmd)\n"
            "rel = parts[parts.index('-C') + 1]\n"
            "target = src / rel\n"
            "buf = io.BytesIO()\n"
            "with tarfile.open(fileobj=buf, mode='w:') as tf:\n"
            "  for dp, dns, fns in os.walk(target):\n"
            "    for fn in sorted(fns):\n"
            "      p = pathlib.Path(dp) / fn\n"
            "      tf.add(p, arcname='./' + str(p.relative_to(target)), recursive=False)\n"
            "  ad = tarfile.TarInfo('./._SKILL.md')\n"
            "  ad.size = 4\n"
            "  tf.addfile(ad, io.BytesIO(b'junk'))\n"
            "sys.stdout.buffer.write(buf.getvalue())\n",
            encoding="utf-8",
        )
        ssh_stub.chmod(0o755)
        home, plat = self.hosts["docker-box"]
        env = {
            **os.environ,
            "HOME": str(home),
            "FAKE_SRC_ROOT": str(self.source_root),
            "PATH": f"{self.bin_dir}:{os.environ['PATH']}",
        }
        cmd = [
            sys.executable, str(FLEET_SYNC), "--apply",
            "--manifest", str(self.manifest),
            "--source-host", "fake-source-host",
            "--home", str(home),
            "--platform", plat,
            "--backup-dir", str(home / "Metisary/Enviroment/backups"),
        ]
        r1 = subprocess.run(cmd, capture_output=True, text=True, env=env)
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        self.assertFalse((home / ".agents/skills/babysit-pr/._SKILL.md").exists())
        self.assertEqual(
            os.readlink(home / ".gemini/config/plugins/i-have-adhd-always/rules/AGENTS.md"),
            "../../i-have-adhd/skills/i-have-adhd/SKILL.md",
        )
        self.assertTrue((home / ".gemini/config/plugins/i-have-adhd-always/rules/AGENTS.md").is_file())
        time.sleep(0.05)
        before = _snapshot_tree(home)
        r2 = subprocess.run(cmd, capture_output=True, text=True, env=env)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertEqual(r2.stdout.strip(), "", f"2nd SSH --apply drifted: {r2.stdout}")
        self.assertEqual(before, _snapshot_tree(home))

    def test_scheduler_install_uninstall_status_macos_and_linux(self) -> None:
        # macOS LaunchAgent
        h_max = self.hosts["max"][0]
        la_dir = h_max / "Library/LaunchAgents"
        env_mac = {
            "FLEET_SYNC_NO_SERVICE": "1",
            "FLEET_SYNC_LAUNCH_AGENTS": str(la_dir),
            "FLEET_SYNC_LOG_DIR": str(h_max / "Library/Logs/fleet-sync"),
        }
        r1 = self._run_sync("max", "install", "--no-config-pull", env_override=env_mac)
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        plist = la_dir / "com.metisary.fleet-sync.plist"
        self.assertTrue(plist.is_file())
        plist_text = plist.read_text()
        self.assertIn("--apply", plist_text)
        self.assertIn("--no-config-pull", plist_text)
        self.assertIn("--manifest", plist_text)
        r2 = self._run_sync("max", "uninstall", env_override=env_mac)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertFalse(plist.exists())

        # Linux systemd --user
        h_io = self.hosts["docker-box"][0]
        sd_dir = h_io / ".config/systemd/user"
        env_lin = {
            "FLEET_SYNC_NO_SERVICE": "1",
            "FLEET_SYNC_SYSTEMD_DIR": str(sd_dir),
            "FLEET_SYNC_LOG_DIR": str(h_io / ".local/state/fleet-sync"),
        }
        r3 = self._run_sync("docker-box", "install", "--no-config-pull", env_override=env_lin)
        self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
        self.assertTrue((sd_dir / "fleet-sync.service").is_file())
        self.assertTrue((sd_dir / "fleet-sync.timer").is_file())
        svc_text = (sd_dir / "fleet-sync.service").read_text()
        self.assertIn("--apply", svc_text)
        self.assertIn("--no-config-pull", svc_text)
        self.assertIn("--manifest", svc_text)
        r4 = self._run_sync("docker-box", "uninstall", env_override=env_lin)
        self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)
        self.assertFalse((sd_dir / "fleet-sync.service").exists())
        self.assertFalse((sd_dir / "fleet-sync.timer").exists())

    def test_codex_toml_comments_array_tables_permissions_and_local_lock_preserved(self) -> None:
        h_io = self.hosts["docker-box"][0]
        (h_io / ".codex").mkdir(parents=True, exist_ok=True)
        (h_io / ".codex/config.toml").write_text(
            '[marketplaces.ponytail] # comment\n'
            'source_type = "git"\n'
            'source = "https://old.example/ponytail.git"\n\n'
            '[[skills.config]]\n'
            'path = "/home/ryan/custom/SKILL.md"\n'
            'enabled = false\n\n'
            '[plugins."ponytail@ponytail"] # installed locally\n'
            'enabled = false\n',
            encoding="utf-8",
        )
        os.chmod(h_io / ".codex/config.toml", 0o600)
        # Destination-only private skill with local overlay + local lock entry
        _make_skill(h_io / ".agents/skills", "private-note")
        (h_io / ".config/devkit").mkdir(parents=True, exist_ok=True)
        (h_io / ".config/devkit/fleet-manifest.local.json").write_text(
            json.dumps({"skills": {"crossOs": ["private-note"]}}) + "\n", encoding="utf-8"
        )
        (h_io / ".agents/.skill-lock.json").write_text(
            json.dumps({"version": 3, "skills": {"private-note": {"source": "local/private"}}}) + "\n",
            encoding="utf-8",
        )
        # Source sidecar ._SKILL.md should be ignored by tree_digest
        (self.source_root / ".agents/skills/babysit-pr/._SKILL.md").write_bytes(b"appledouble")

        res = self._run_sync("docker-box", "--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        toml_text = (h_io / ".codex/config.toml").read_text()
        self.assertEqual(toml_text.count('ponytail@ponytail'), 1, toml_text)
        self.assertIn("[[skills.config]]", toml_text)
        self.assertIn('path = "/home/ryan/custom/SKILL.md"', toml_text)
        self.assertEqual(stat.S_IMODE((h_io / ".codex/config.toml").stat().st_mode), 0o600)

        lock_after = json.loads((h_io / ".agents/.skill-lock.json").read_text())
        self.assertIn("private-note", lock_after["skills"])
        self.assertIn("babysit-pr", lock_after["skills"])

        archives = list((h_io / "Metisary/Enviroment/backups").glob("fleet-sync-*.tar.gz"))
        self.assertTrue(archives)
        self.assertEqual(stat.S_IMODE(archives[0].stat().st_mode), 0o600)

        # 2nd apply remains 0 diffs even with ._SKILL.md in source tree
        res2 = self._run_sync("docker-box", "--apply")
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)
        self.assertEqual(res2.stdout.strip(), "", res2.stdout)

    def test_agent_locations_reconciles_drifted_claude_hooks(self) -> None:
        h_io = self.hosts["docker-box"][0]
        # Seed config repo scripts/agent-locations and hooks/ inside the synthetic host home
        cfg_root = h_io / "Metisary/Enviroment/config"
        (cfg_root / "scripts").mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(__file__).with_name("agent-locations"), cfg_root / "scripts/agent-locations")
        shutil.copy2(Path(__file__).with_name("canonical-paths.sh"), cfg_root / "scripts/canonical-paths.sh")
        shutil.copytree(Path(__file__).resolve().parent.parent / "hooks", cfg_root / "hooks")
        # Seed a drifted ~/.claude/settings.json lacking DevKit hooks
        (h_io / ".claude").mkdir(parents=True, exist_ok=True)
        (h_io / ".claude/settings.json").write_text(json.dumps({"model": "sonnet"}) + "\n", encoding="utf-8")
        # Enable agentLocations in the synthetic manifest
        manifest_data = json.loads(self.manifest.read_text(encoding="utf-8"))
        manifest_data["agentLocations"] = {"enabled": True}
        self.manifest.write_text(json.dumps(manifest_data) + "\n", encoding="utf-8")

        plan = self._run_sync("docker-box", "--json")
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        plan_obj = json.loads(plan.stdout)
        al_actions = [a for a in plan_obj["actions"] if a["kind"] == "run_agent_locations"]
        self.assertEqual(len(al_actions), 1, plan_obj["actions"])
        self.assertTrue(al_actions[0]["destructive"])

        apply_res = self._run_sync("docker-box", "--apply")
        self.assertEqual(apply_res.returncode, 0, apply_res.stdout + apply_res.stderr)
        settings_after = json.loads((h_io / ".claude/settings.json").read_text(encoding="utf-8"))
        serialized = json.dumps(settings_after)
        self.assertIn("t3-fleet-host.py", serialized)
        self.assertIn("claude-output-scrub.py", serialized)
        self.assertEqual(settings_after.get("model"), "sonnet")

        # Subsequent plan should have 0 run_agent_locations actions
        plan2 = self._run_sync("docker-box", "--json")
        self.assertEqual(plan2.returncode, 0, plan2.stdout + plan2.stderr)
        plan2_obj = json.loads(plan2.stdout)
        self.assertEqual([a for a in plan2_obj["actions"] if a["kind"] == "run_agent_locations"], [])


if __name__ == "__main__":
    unittest.main()
