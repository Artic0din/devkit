#!/usr/bin/env python3
"""Offline tests for scripts/t3-settings-sync: three fake Macs, each with its own HOME, no real ssh."""

import importlib.util
from importlib.machinery import SourceFileLoader
import io
import json
import os
from pathlib import Path
import plistlib
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_loader = SourceFileLoader("t3_settings_sync", str(HERE / "t3-settings-sync"))
sync = importlib.util.module_from_spec(importlib.util.spec_from_loader(_loader.name, _loader))
sys.modules[_loader.name] = sync
_loader.exec_module(sync)

T0 = time.time() - 10_000


class Fleet:
    """Three Macs as temp HOME folders. The fake ssh layer runs the real host script in each."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.down: set[str] = set()
        self.before_write = {}  # host -> callable run just before that host's write call
        self.write_calls: list[str] = []

    def home(self, host: str) -> Path:
        return self.tmp / host

    def path(self, host: str, name: str) -> Path:
        if name == "models.md":
            return self.home(host) / ".config/t3-pstack/models.md"
        return self.home(host) / ".t3/userdata" / name

    def put(self, host: str, name: str, value, at: float):
        path = self.path(host, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if name == "models.md" else json.dumps(value))
        os.utime(path, (at, at))

    def get(self, host: str, name: str):
        path = self.path(host, name)
        if not path.exists():
            return None
        return path.read_text() if name == "models.md" else json.loads(path.read_text())

    def edit(self, host: str, name: str, at: float, **changes):
        doc = self.get(host, name) or {}
        for key, value in changes.items():
            if value is None:
                doc.pop(key, None)
            else:
                doc[key] = value
        self.put(host, name, doc, at)

    def run_on(self, host: str, src: str, local: bool):
        if host in self.down:
            return subprocess.CompletedProcess([host], 255, "", f"ssh: connect to host {host}: Operation timed out")
        if "print(json.dumps(write_host(" in src:
            self.write_calls.append(host)
            if host in self.before_write:
                self.before_write.pop(host)()
        home = self.home(host)
        home.mkdir(parents=True, exist_ok=True)
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "PATH": os.environ.get("PATH", "")}
        return subprocess.run([sys.executable, "-I", "-"], input=src, env=env, capture_output=True, text=True)

    def sync(self, local: str = "rex", apply: bool = True, peers=None) -> tuple[int, str]:
        peers = peers or [h for h in sync.FLEET if h != local]
        buf = io.StringIO()
        with patch.object(sync, "run_on", side_effect=self.run_on), \
             patch.object(sync, "LOGS", self.tmp / "logs"), \
             patch("sys.stdout", buf):
            rc = sync.sync(local, peers, apply)
        return rc, buf.getvalue()


def changes(out: str) -> list[str]:
    return sorted(line for line in out.splitlines() if not line.startswith("---"))


class FleetTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fleet = Fleet(Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    def seed_in_sync(self, settings=None, client=None):
        """All three Macs hold the same files and a first run has recorded state."""
        for host in sync.FLEET:
            self.fleet.put(host, "settings.json", settings or {"chatWidth": 900}, T0)
            self.fleet.put(host, "client-settings.json", client or {"fontSizeCode": 13}, T0)
        rc, out = self.fleet.sync()
        self.assertEqual((rc, changes(out)), (0, []))
        self.fleet.write_calls.clear()


class ConvergenceTest(FleetTestCase):
    def test_an_edit_on_any_one_mac_reaches_the_other_two(self):
        for editor in sync.FLEET:
            with self.subTest(editor=editor):
                self.tearDown()
                self.setUp()
                self.seed_in_sync()
                self.fleet.edit(editor, "settings.json", T0 + 100, chatWidth=1200)
                rc, out = self.fleet.sync()
                others = [h for h in sync.FLEET if h != editor]
                self.assertEqual(rc, 0)
                self.assertEqual(changes(out), sorted(f"{h}\tsettings.json\tchatWidth\tfrom {editor}" for h in others))
                for host in sync.FLEET:
                    self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1200})

    def test_two_macs_editing_different_keys_both_survive(self):
        self.seed_in_sync({"chatWidth": 900, "theme": "dark"})
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1000)
        self.fleet.edit("ace", "settings.json", T0 + 50, theme="light")
        self.assertEqual(self.fleet.sync()[0], 0)
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1000, "theme": "light"})

    def test_two_macs_editing_the_same_key_the_later_mtime_wins(self):
        self.seed_in_sync()
        self.fleet.edit("max", "settings.json", T0 + 200, chatWidth=1000)
        self.fleet.edit("ace", "settings.json", T0 + 300, chatWidth=1100)
        rc, out = self.fleet.sync(local="max")
        self.assertEqual(changes(out), [
            "max\tsettings.json\tchatWidth\tfrom ace",
            "rex\tsettings.json\tchatWidth\tfrom ace",
        ])
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1100})

    def test_a_received_write_does_not_bounce_back(self):
        self.seed_in_sync()
        self.fleet.edit("ace", "settings.json", T0 + 100, chatWidth=1200)
        self.fleet.sync()
        mtimes = {h: self.fleet.path(h, "settings.json").stat().st_mtime for h in sync.FLEET}
        self.fleet.write_calls.clear()
        for local in sync.FLEET:
            rc, out = self.fleet.sync(local=local)
            self.assertEqual((rc, changes(out)), (0, []))
        self.assertEqual(self.fleet.write_calls, [])
        self.assertEqual({h: self.fleet.path(h, "settings.json").stat().st_mtime for h in sync.FLEET}, mtimes)

    def test_a_deleted_key_is_deleted_everywhere(self):
        self.seed_in_sync({"chatWidth": 900, "threadTitleInstructions": "short"})
        self.fleet.edit("max", "settings.json", T0 + 100, threadTitleInstructions=None)
        rc, out = self.fleet.sync()
        self.assertEqual(changes(out), [
            "ace\tsettings.json\tthreadTitleInstructions\tfrom max",
            "rex\tsettings.json\tthreadTitleInstructions\tfrom max",
        ])
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 900})

    def test_a_null_value_syncs_as_a_value_not_a_deletion(self):
        self.seed_in_sync({"chatWidth": 900, "fallbackModelSelection": {"instanceId": "codex"}})
        path = self.fleet.path("max", "settings.json")
        path.write_text(json.dumps({"chatWidth": 900, "fallbackModelSelection": None}))
        os.utime(path, (T0 + 100, T0 + 100))
        self.fleet.sync()
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 900, "fallbackModelSelection": None})

    def test_first_run_without_state_takes_the_newest_file_per_differing_key(self):
        self.fleet.put("max", "settings.json", {"chatWidth": 900, "theme": "dark", "maxOnly": 1}, T0 + 10)
        self.fleet.put("rex", "settings.json", {"chatWidth": 1000, "theme": "dark"}, T0 + 30)
        self.fleet.put("ace", "settings.json", {"chatWidth": 1100, "theme": "light"}, T0 + 20)
        rc, out = self.fleet.sync(local="ace")
        self.assertEqual(rc, 0)
        self.assertEqual(changes(out), [
            "ace\tsettings.json\tchatWidth\tfrom rex",
            "ace\tsettings.json\tmaxOnly\tfrom max",
            "ace\tsettings.json\ttheme\tfrom rex",
            "max\tsettings.json\tchatWidth\tfrom rex",
            "rex\tsettings.json\tmaxOnly\tfrom max",
        ])
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1000, "theme": "dark", "maxOnly": 1})

    def test_a_tie_is_broken_by_fleet_order_whichever_mac_runs(self):
        for local in sync.FLEET:
            with self.subTest(local=local):
                self.tearDown()
                self.setUp()
                self.fleet.put("max", "settings.json", {"chatWidth": 900}, T0)
                self.fleet.put("rex", "settings.json", {"chatWidth": 1000}, T0)
                self.fleet.put("ace", "settings.json", {"chatWidth": 1100}, T0)
                self.fleet.sync(local=local)
                for host in sync.FLEET:
                    self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 900})

    def test_microphones_load_balancing_and_provider_instances_sync_like_any_key(self):
        self.seed_in_sync({"providerInstances": {"codex": {}}}, {"voiceMicrophone": "old", "loadBalancingWeights": {}})
        self.fleet.edit("max", "client-settings.json", T0 + 100,
                        voiceMicrophone="MacBook Pro Microphone", loadBalancingWeights={"rex": 2, "ace": 1})
        self.fleet.edit("ace", "settings.json", T0 + 100, providerInstances={"codex": {}, "devin": {"driver": "acpRegistry"}})
        self.fleet.sync()
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "client-settings.json"),
                             {"voiceMicrophone": "MacBook Pro Microphone", "loadBalancingWeights": {"rex": 2, "ace": 1}})
            self.assertEqual(self.fleet.get(host, "settings.json"),
                             {"providerInstances": {"codex": {}, "devin": {"driver": "acpRegistry"}}})

    def test_keybindings_and_models_md_sync_as_whole_files(self):
        self.seed_in_sync()
        self.fleet.put("ace", "keybindings.json", [{"key": "mod+k", "command": "x"}], T0 + 100)
        self.fleet.put("max", "models.md", "# defaults: 3\n", T0 + 100)
        rc, out = self.fleet.sync()
        self.assertIn("rex\tkeybindings.json\t(whole file)\tfrom ace", changes(out))
        self.assertIn("ace\tmodels.md\t(whole file)\tfrom max", changes(out))
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "keybindings.json"), [{"key": "mod+k", "command": "x"}])
            self.assertEqual(self.fleet.get(host, "models.md"), "# defaults: 3\n")

    def test_dry_run_reports_and_writes_nothing(self):
        self.seed_in_sync()
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        rc, out = self.fleet.sync(apply=False)
        self.assertEqual(changes(out), [
            "ace\tsettings.json\tchatWidth\tfrom max",
            "rex\tsettings.json\tchatWidth\tfrom max",
        ])
        self.assertEqual(self.fleet.write_calls, [])
        self.assertEqual(self.fleet.get("rex", "settings.json"), {"chatWidth": 900})


class FailureTest(FleetTestCase):
    def test_an_unreachable_mac_is_skipped_and_the_run_fails_while_the_others_converge(self):
        self.seed_in_sync()
        self.fleet.down.add("ace")
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        rc, out = self.fleet.sync()
        self.assertEqual(rc, 1)
        self.assertIn("ace\tunreachable or failed: ssh: connect to host ace: Operation timed out", out)
        self.assertEqual(self.fleet.get("rex", "settings.json"), {"chatWidth": 1200})
        self.assertEqual(self.fleet.get("ace", "settings.json"), {"chatWidth": 900})
        self.fleet.down.clear()
        rc, out = self.fleet.sync()
        self.assertEqual((rc, changes(out)), (0, ["ace\tsettings.json\tchatWidth\tfrom max"]))

    def test_a_file_changed_during_the_run_is_skipped_then_converges_next_run(self):
        self.seed_in_sync()
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        late = time.time() + 5
        self.fleet.before_write["ace"] = lambda: self.fleet.edit("ace", "settings.json", late, theme="light")
        rc, out = self.fleet.sync()
        self.assertEqual(rc, 0)
        self.assertIn("ace\tsettings.json\tskipped: changed during sync, next run retries", out)
        self.assertNotIn("ace\tsettings.json\tchatWidth\tfrom max", out)
        self.assertEqual(self.fleet.get("ace", "settings.json"), {"chatWidth": 900, "theme": "light"})
        self.fleet.sync()
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1200, "theme": "light"})


class ProjectOverrideTest(FleetTestCase):
    def add_project(self, host: str, pid: str, remote):
        repo = self.fleet.home(host) / "Projects" / pid
        repo.mkdir(parents=True)
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
        if remote:
            subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", remote], check=True)
        db = self.fleet.home(host) / ".t3/userdata/statev2.sqlite"
        db.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(db))
        con.execute("CREATE TABLE IF NOT EXISTS projection_projects (project_id TEXT, workspace_root TEXT, deleted_at TEXT)")
        con.execute("INSERT INTO projection_projects VALUES (?, ?, NULL)", (pid, str(repo)))
        con.commit()
        con.close()

    def test_project_overrides_translate_across_project_ids_and_unmapped_ones_stay(self):
        molt = "https://github.com/Artic0din/Molt.git"
        self.add_project("max", "m-molt", molt)
        self.add_project("rex", "r-molt", "git@github.com:Artic0din/Molt.git")
        self.add_project("ace", "a-molt", molt)
        self.add_project("ace", "a-local", None)
        scripts = [{"id": "setup", "command": "uv sync"}]
        per_project = {"defaultAutoPull": True, "reviewGuideModelSelection": {"instanceId": "codex", "model": "m"}}
        self.fleet.put("max", "settings.json", {
            "projectScriptOverrides": {"m-molt": scripts},
            "projectSettingsOverrides": {"m-molt": per_project},
        }, T0 + 100)
        self.fleet.put("rex", "settings.json", {"projectSettingsOverrides": {"r-molt": {"defaultAutoPull": False}}}, T0)
        self.fleet.put("ace", "settings.json", {"projectScriptOverrides": {"a-local": [{"id": "mine"}]}}, T0)

        rc, out = self.fleet.sync(apply=False)
        self.assertIn("ace\tsettings.json\tprojectScriptOverrides/a-local\tunmapped, stays on ace", out)
        self.assertIn("rex\tsettings.json\tprojectSettingsOverrides/github.com/artic0din/molt\tfrom max", out)
        self.assertEqual(self.fleet.sync()[0], 0)

        self.assertEqual(self.fleet.get("rex", "settings.json"), {
            "projectScriptOverrides": {"r-molt": scripts},
            "projectSettingsOverrides": {"r-molt": per_project},
        })
        self.assertEqual(self.fleet.get("ace", "settings.json"), {
            "projectScriptOverrides": {"a-local": [{"id": "mine"}], "a-molt": scripts},
            "projectSettingsOverrides": {"a-molt": per_project},
        })
        self.assertEqual(self.fleet.get("max", "settings.json")["projectScriptOverrides"], {"m-molt": scripts})

        self.fleet.edit("rex", "settings.json", T0 + 500, projectScriptOverrides={})
        self.fleet.sync()
        self.assertEqual(self.fleet.get("max", "settings.json")["projectScriptOverrides"], {})
        self.assertEqual(self.fleet.get("ace", "settings.json")["projectScriptOverrides"], {"a-local": [{"id": "mine"}]})


class HelpersTest(unittest.TestCase):
    def test_canonical_repo_key_normalizes_https_and_ssh_remotes(self):
        self.assertEqual(sync.canonical_repo_key("https://github.com/Artic0din/Molt.git"), "github.com/artic0din/molt")
        self.assertEqual(sync.canonical_repo_key("https://github.com:443/Artic0din/Molt.git"), "github.com/artic0din/molt")
        self.assertEqual(sync.canonical_repo_key("git@github.com:Plaintext-Lab/Pulse.git"), "github.com/plaintext-lab/pulse")
        self.assertEqual(sync.canonical_repo_key("ssh://git@github.com:22/Artic0din/devkit/"), "github.com/artic0din/devkit")
        self.assertEqual(sync.canonical_repo_key("ssh://git@altssh.gitlab.com:443/org/repo.git"), "gitlab.com/org/repo")
        self.assertNotEqual(
            sync.canonical_repo_key("alice@git.internal:app.git"),
            sync.canonical_repo_key("bob@git.internal:app.git"),
        )
        self.assertIsNone(sync.canonical_repo_key("file://localhost/tmp/mirror/Molt.git"))
        self.assertIsNone(sync.canonical_repo_key("/tmp/local-bare.git"))
        self.assertIsNone(sync.canonical_repo_key(""))

    def test_resolve_project_keys_prefers_primary_checkout_and_skips_ambiguous_clones(self):
        rows = [
            ("max-molt", "/Users/r/Projects/Molt", "https://github.com/Artic0din/Molt"),
            ("wt-molt", "/Users/r/Enviroment/worktrees/molt/feat", "https://github.com/Artic0din/Molt.git"),
            ("dup-1", "/Users/r/Projects/app-a", "https://github.com/Artic0din/app"),
            ("dup-2", "/Users/r/Projects/app-b", "https://github.com/Artic0din/app"),
            ("wt-only", "/Users/r/Enviroment/worktrees/solo/branch", "https://github.com/Artic0din/solo"),
        ]
        self.assertEqual(
            sync.resolve_project_keys(rows),
            {"github.com/artic0din/molt": "max-molt", "github.com/artic0din/solo": "wt-only"},
        )


class ReportAndInstallTest(FleetTestCase):
    def test_server_version_skew_is_reported(self):
        for host, version in (("max", "0.1.14"), ("rex", "0.1.14"), ("ace", "0.1.13")):
            path = self.fleet.path(host, "server-runtime.json")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"serverVersion": version}))
        rc, out = self.fleet.sync(apply=False)
        self.assertIn("server-runtime.json\tversion skew: max=0.1.14 rex=0.1.14 ace=0.1.13", out)

    def test_install_without_hosts_runs_apply_with_no_hosts_and_watches_every_synced_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                **os.environ,
                "T3_SETTINGS_SYNC_LAUNCH_AGENTS": tmp,
                "T3_SETTINGS_SYNC_LOG_DIR": tmp,
                "T3_SETTINGS_SYNC_NO_LAUNCHCTL": "1",
                "XDG_CONFIG_HOME": f"{tmp}/xdg",
            }
            subprocess.run([sys.executable, "-I", str(HERE / "t3-settings-sync"), "install"], env=env, check=True, capture_output=True)
            with (Path(tmp) / f"{sync.LABEL}.plist").open("rb") as handle:
                plist = plistlib.load(handle)
            self.assertEqual(plist["ProgramArguments"][-1], "--apply")
            self.assertEqual([Path(p).name for p in plist["WatchPaths"]],
                             ["settings.json", "client-settings.json", "keybindings.json", "models.md"])
            self.assertEqual(plist["EnvironmentVariables"], {"XDG_CONFIG_HOME": f"{tmp}/xdg"})


if __name__ == "__main__":
    unittest.main()
