#!/usr/bin/env python3
"""Offline tests for scripts/t3-settings-sync: three fake Macs, each with its own HOME, no real ssh."""

import importlib.util
from importlib.machinery import SourceFileLoader
import io
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_loader = SourceFileLoader("t3_settings_sync", str(HERE / "t3-settings-sync"))
sync = importlib.util.module_from_spec(importlib.util.spec_from_loader(_loader.name, _loader))
sys.modules[_loader.name] = sync
_loader.exec_module(sync)

T0 = time.time() - 10_000


# Code spliced into the host script of one fake Mac, just before it runs read_host or write_host.
def clock_ahead(seconds: float) -> str:
    return f"""
import time as _time
_real_time = _time.time
_time.time = lambda: _real_time() + {seconds}
"""


CLOCK_10S_AHEAD = clock_ahead(10)
SLOW_PROJECT_SCAN = """
_real_rows = project_rows
def project_rows():
    __import__("time").sleep(3)
    return _real_rows()
"""
SLOW_SETTINGS_WRITE = """
_real_write = write_atomic
def write_atomic(path, text, *rest):
    if path.name == "settings.json":
        __import__("time").sleep(0.5)
    return _real_write(path, text, *rest)
"""
PAUSE_AFTER_FIRST_WRITE = """
_real_write = write_atomic
_done = []
def write_atomic(path, text, *rest):
    wrote = _real_write(path, text, *rest)
    _done.append(path)
    if len(_done) == 1:
        (HOME / "mid-write").touch()
        __import__("time").sleep(1)
    return wrote
"""
CRASH_ON_SECOND_WRITE = """
_real_write = write_atomic
_done = []
def write_atomic(path, text, *rest):
    _done.append(path)
    if len(_done) == 2:
        raise SystemExit("simulated crash")
    return _real_write(path, text, *rest)
"""
T3_EDITS_CLIENT_SETTINGS_MID_WRITE = """
_real_write = write_atomic
def write_atomic(path, text, *rest):
    wrote = _real_write(path, text, *rest)
    if path.name == "settings.json":
        client = path.with_name("client-settings.json")
        client.write_text(json.dumps(dict(json.loads(client.read_text()), voiceMicrophone="ace-mic")))
    return wrote
"""
T3_SAVES_SETTINGS_WHILE_SYNC_STAGES_IT = """
_real_mkstemp = tempfile.mkstemp
def _mkstemp(*args, **kwargs):
    made = _real_mkstemp(*args, **kwargs)
    if kwargs.get("prefix") == "settings.json.sync-":
        path = USERDATA / "settings.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), theme="ace-theme")))
    return made
tempfile.mkstemp = _mkstemp
"""


class Fleet:
    """Three Macs as temp HOME folders. The fake ssh layer runs the real host script in each."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.down: set[str] = set()
        self.before_write = {}  # host -> callable run once, just before that host's next write call
        self.gates = {}  # host -> callable run before every write call to that host
        self.inject = {}  # (host, "read" | "write") -> code spliced into the host script
        self.platforms = {}  # host -> sys.platform reported by read_host (defaults to "darwin")
        self.skews = {}  # host -> seconds its clock runs ahead, also when it orchestrates
        self.write_calls: list[str] = []

    def skew(self, host: str, seconds: float):
        self.inject[host, "read"] = self.inject[host, "write"] = clock_ahead(seconds)
        self.skews[host] = seconds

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

    def state(self, host: str) -> dict:
        path = self.home(host) / ".t3/userdata/fleet-sync-state.json"
        return json.loads(path.read_text()) if path.exists() else {}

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
        kind = "write" if "print(json.dumps(write_host(" in src else "read"
        if kind == "write":
            self.write_calls.append(host)
            if host in self.before_write:
                self.before_write.pop(host)()
            if host in self.gates:
                self.gates[host]()
        if (host, kind) in self.inject:
            src = src.replace("\nprint(json.dumps(", f"\n{self.inject[host, kind]}\nprint(json.dumps(", 1)
        home = self.home(host)
        home.mkdir(parents=True, exist_ok=True)
        env = {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "PATH": os.environ.get("PATH", ""),
            "T3_SETTINGS_SYNC_PLATFORM": self.platforms.get(host, "darwin"),
        }
        return subprocess.run([sys.executable, "-I", "-"], input=src, env=env, capture_output=True, text=True)

    def sync(self, local: str = "rex", apply: bool = True, peers=None) -> tuple[int, str]:
        peers = peers or [h for h in sync.FLEET if h != local]
        buf = io.StringIO()
        skew = self.skews.get(local, 0)
        clock = types.SimpleNamespace(time=lambda: time.time() + skew)
        with patch.object(sync, "run_on", side_effect=self.run_on), \
             patch.object(sync, "LOGS", self.tmp / "logs"), \
             patch.object(sync, "time", clock), \
             patch("sys.stdout", buf):
            rc = sync.sync(local, peers, apply)
        return rc, buf.getvalue()


def changes(out: str) -> list[str]:
    return sorted(line for line in out.splitlines() if not line.startswith("---"))


class FleetTestCase(unittest.TestCase):
    FLEET_HOSTS = ("max", "rex", "ace")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fleet = Fleet(Path(self._tmp.name))
        self._fleet_patch = patch.object(sync, "FLEET", self.FLEET_HOSTS)
        self._fleet_patch.start()

    def tearDown(self):
        self._fleet_patch.stop()
        self._tmp.cleanup()

    def restart(self):
        """A fresh fleet, for each subTest."""
        self.tearDown()
        self.setUp()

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
                self.restart()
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

    def test_first_run_without_state_takes_max_values_for_every_differing_key(self):
        self.fleet.put("max", "settings.json", {"chatWidth": 900, "theme": "dark", "maxOnly": 1}, T0 + 10)
        self.fleet.put("rex", "settings.json", {"chatWidth": 1000, "theme": "dark", "rexOnly": 2}, T0 + 30)
        self.fleet.put("ace", "settings.json", {"chatWidth": 1100, "theme": "light"}, T0 + 20)
        rc, out = self.fleet.sync(local="ace")
        self.assertEqual(rc, 0)
        self.assertEqual(changes(out), [
            "ace\tsettings.json\tchatWidth\tfrom max",
            "ace\tsettings.json\tmaxOnly\tfrom max",
            "ace\tsettings.json\trexOnly\tfrom rex",
            "ace\tsettings.json\ttheme\tfrom max",
            "max\tsettings.json\trexOnly\tfrom rex",
            "rex\tsettings.json\tchatWidth\tfrom max",
            "rex\tsettings.json\tmaxOnly\tfrom max",
        ])
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"),
                             {"chatWidth": 900, "theme": "dark", "maxOnly": 1, "rexOnly": 2})

    def test_environment_name_stays_local_to_each_mac(self):
        names = {"max": "Max", "rex": "Rex", "ace": "Ace"}
        for host, env_name in names.items():
            self.fleet.put(host, "settings.json", {"environmentName": env_name, "chatWidth": 900 if host == "max" else 1000}, T0)
        rc, out = self.fleet.sync()
        self.assertEqual(rc, 0, out)
        self.assertNotIn("environmentName", out)
        for host, env_name in names.items():
            self.assertEqual(self.fleet.get(host, "settings.json"), {"environmentName": env_name, "chatWidth": 900})
            self.assertNotIn("environmentName", self.fleet.state(host).get("settings.json", {}))

        self.fleet.edit("rex", "settings.json", T0 + 100, environmentName="Europa")
        rc, out = self.fleet.sync(local="rex")
        self.assertEqual((rc, changes(out)), (0, []))
        self.assertEqual(self.fleet.get("max", "settings.json")["environmentName"], "Max")
        self.assertEqual(self.fleet.get("rex", "settings.json")["environmentName"], "Europa")
        self.assertEqual(self.fleet.get("ace", "settings.json")["environmentName"], "Ace")

        self.fleet.edit("max", "settings.json", T0 + 200, chatWidth=1200)
        rc, out = self.fleet.sync(local="max")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.fleet.get("max", "settings.json"), {"environmentName": "Max", "chatWidth": 1200})
        self.assertEqual(self.fleet.get("rex", "settings.json"), {"environmentName": "Europa", "chatWidth": 1200})
        self.assertEqual(self.fleet.get("ace", "settings.json"), {"environmentName": "Ace", "chatWidth": 1200})

    def test_provider_instance_home_paths_translate_across_hosts_without_churn(self):
        self.seed_in_sync()
        max_home = str(self.fleet.home("max"))
        max_opencode = str(self.fleet.home("max") / ".t3/tools/opencode/node_modules/.bin/opencode")
        self.fleet.edit("max", "settings.json", T0 + 100, providerInstances={
            "airouter": {
                "driver": "opencode",
                "config": {"binaryPath": max_opencode},
                "environment": [{"name": "OPENCODE_CONFIG_CONTENT", "value": "{}"}],
            },
            "claudeAgent": {"driver": "claudeAgent", "config": {"binaryPath": "claude", "homePath": max_home}},
        })
        rc, out = self.fleet.sync(local="max")
        self.assertEqual(rc, 0, out)
        for host in sync.FLEET:
            expected_home = str(self.fleet.home(host))
            expected_bin = str(self.fleet.home(host) / ".t3/tools/opencode/node_modules/.bin/opencode")
            doc = self.fleet.get(host, "settings.json")
            self.assertEqual(doc["providerInstances"]["airouter"]["config"]["binaryPath"], expected_bin)
            self.assertEqual(doc["providerInstances"]["claudeAgent"]["config"]["binaryPath"], "claude")
            self.assertEqual(doc["providerInstances"]["claudeAgent"]["config"]["homePath"], expected_home)
        self.fleet.write_calls.clear()
        for local in sync.FLEET:
            rc, out = self.fleet.sync(local=local)
            self.assertEqual((rc, changes(out)), (0, []))
        self.assertEqual(self.fleet.write_calls, [])

    def test_redacted_secret_flags_stay_local_and_never_clobber_peers(self):
        self.seed_in_sync()
        kodus_stored = {
            "kodus": {
                "enabled": True,
                "oauth": {"clientId": "cid", "clientSecret": "", "clientSecretRedacted": True},
                "transport": {
                    "type": "http",
                    "url": "https://kodus.example/mcp",
                    "headers": [
                        {"name": "x-team-key", "value": "", "sensitive": True, "valueRedacted": True},
                        {"name": "x-null-key", "value": None, "valueRedacted": True},
                    ],
                },
            }
        }
        airouter_stored = {
            "airouter": {
                "driver": "opencode",
                "environment": [{"name": "AIROUTER_API_KEY", "value": "", "sensitive": True, "valueRedacted": True}],
            }
        }
        self.fleet.edit("max", "settings.json", T0 + 100, mcpServers=kodus_stored, providerInstances=airouter_stored)
        rc, out = self.fleet.sync(local="max")
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.fleet.get("max", "settings.json")["mcpServers"]["kodus"]["oauth"]["clientSecretRedacted"])
        self.assertTrue(self.fleet.get("max", "settings.json")["mcpServers"]["kodus"]["transport"]["headers"][0]["valueRedacted"])
        self.assertTrue(self.fleet.get("max", "settings.json")["mcpServers"]["kodus"]["transport"]["headers"][1]["valueRedacted"])
        self.assertTrue(self.fleet.get("max", "settings.json")["providerInstances"]["airouter"]["environment"][0]["valueRedacted"])
        self.assertNotIn("clientSecretRedacted", self.fleet.get("rex", "settings.json")["mcpServers"]["kodus"]["oauth"])
        self.assertNotIn("valueRedacted", self.fleet.get("rex", "settings.json")["mcpServers"]["kodus"]["transport"]["headers"][0])
        self.assertNotIn("valueRedacted", self.fleet.get("rex", "settings.json")["mcpServers"]["kodus"]["transport"]["headers"][1])
        self.assertNotIn("valueRedacted", self.fleet.get("rex", "settings.json")["providerInstances"]["airouter"]["environment"][0])

        kodus_plus = {
            **self.fleet.get("rex", "settings.json")["mcpServers"],
            "sosumi": {"enabled": True, "transport": {"type": "http", "url": "https://sosumi.ai/mcp", "headers": []}},
        }
        self.fleet.edit("rex", "settings.json", T0 + 200, mcpServers=kodus_plus)
        rc, out = self.fleet.sync(local="max")
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.fleet.get("max", "settings.json")["mcpServers"]["kodus"]["oauth"]["clientSecretRedacted"])
        self.assertTrue(self.fleet.get("max", "settings.json")["mcpServers"]["kodus"]["transport"]["headers"][0]["valueRedacted"])
        self.assertTrue(self.fleet.get("max", "settings.json")["mcpServers"]["kodus"]["transport"]["headers"][1]["valueRedacted"])
        self.assertIn("sosumi", self.fleet.get("max", "settings.json")["mcpServers"])
        self.assertNotIn("valueRedacted", self.fleet.get("rex", "settings.json")["mcpServers"]["kodus"]["transport"]["headers"][0])

        rex_doc = self.fleet.get("rex", "settings.json")
        rex_doc["mcpServers"]["kodus"]["transport"]["headers"][0]["valueRedacted"] = True
        self.fleet.put("rex", "settings.json", rex_doc, T0 + 300)
        self.fleet.write_calls.clear()
        rc, out = self.fleet.sync(local="max")
        self.assertEqual((rc, changes(out)), (0, []))
        self.assertEqual(self.fleet.write_calls, [])

    def test_redacted_flags_restore_in_unnamed_and_duplicate_named_lists(self):
        existing = {
            "srv": {
                "items": [
                    {"value": "", "sensitive": True, "valueRedacted": True},
                    {"value": "", "sensitive": True, "valueRedacted": False},
                ],
                "headers": [
                    {"name": "x-key", "value": "", "sensitive": True, "valueRedacted": True},
                    {"name": "x-key", "value": "", "sensitive": True, "valueRedacted": False},
                ],
            }
        }
        stripped = sync.strip_redacted_flags(existing)
        restored = sync.restore_redacted_flags(stripped, existing)
        self.assertEqual(restored, existing)

    def test_removing_first_duplicate_header_keeps_surviving_headers_secret_flag(self):
        existing = {
            "srv": {
                "headers": [
                    {"name": "x-token", "value": "plain"},
                    {"name": "x-token", "value": "", "sensitive": True, "valueRedacted": True},
                ]
            }
        }
        synced = {
            "srv": {
                "headers": [
                    {"name": "x-token", "value": "", "sensitive": True},
                ]
            }
        }
        restored = sync.restore_redacted_flags(synced, existing)
        self.assertEqual(
            restored["srv"]["headers"],
            [{"name": "x-token", "value": "", "sensitive": True, "valueRedacted": True}],
        )

    def test_legacy_shared_provider_path_from_later_fleet_host_migrates_to_portable_home(self):
        ace_opencode = str(self.fleet.home("ace") / ".t3/tools/opencode/node_modules/.bin/opencode")
        legacy_providers = {
            "airouter": {
                "driver": "opencode",
                "config": {"binaryPath": ace_opencode},
                "environment": [{"name": "AIROUTER_API_KEY", "value": "", "sensitive": True, "valueRedacted": True}],
            }
        }
        legacy_hash = sync.digest(legacy_providers)
        for host in sync.FLEET:
            self.fleet.put(host, "settings.json", {"providerInstances": legacy_providers}, T0)
            self.fleet.put(host, "client-settings.json", {"fontSizeCode": 13}, T0)
            self.fleet.put(host, "fleet-sync-state.json", {
                "settings.json": {"providerInstances": {"hash": legacy_hash, "v": 1, "at": float(T0)}},
                "client-settings.json": {"fontSizeCode": {"hash": sync.digest(13), "v": 1, "at": float(T0)}},
            }, T0)
        rc, out = self.fleet.sync(local="max")
        self.assertEqual(rc, 0, out)
        for host in sync.FLEET:
            expected = str(self.fleet.home(host) / ".t3/tools/opencode/node_modules/.bin/opencode")
            doc = self.fleet.get(host, "settings.json")
            self.assertEqual(doc["providerInstances"]["airouter"]["config"]["binaryPath"], expected)
            self.assertTrue(doc["providerInstances"]["airouter"]["environment"][0]["valueRedacted"])

    def test_upgrade_from_pre_normalization_state_hashes_does_not_overwrite_newer_peer_edit(self):
        kodus_old = {
            "kodus": {
                "enabled": True,
                "transport": {
                    "type": "http",
                    "url": "https://kodus.example/mcp",
                    "headers": [{"name": "x-team-key", "value": "", "sensitive": True, "valueRedacted": True}],
                },
            }
        }
        kodus_new = {
            **kodus_old,
            "sosumi": {"enabled": True, "transport": {"type": "http", "url": "https://sosumi.ai/mcp", "headers": []}},
        }
        self.seed_in_sync({"mcpServers": kodus_old})
        legacy_hash = sync.digest(kodus_old)
        for host in sync.FLEET:
            state_path = self.fleet.path(host, "fleet-sync-state.json")
            state = json.loads(state_path.read_text())
            state["settings.json"]["mcpServers"]["hash"] = legacy_hash
            state_path.write_text(json.dumps(state))
        # rex edits mcpServers earlier, while max's file mtime was bumped later without changing mcpServers.
        self.fleet.edit("rex", "settings.json", T0 + 100, mcpServers=kodus_new)
        self.fleet.edit("max", "settings.json", T0 + 200, environmentName="Metis")
        rc, out = self.fleet.sync(local="max")
        self.assertEqual(rc, 0, out)
        for host in sync.FLEET:
            self.assertIn("sosumi", self.fleet.get(host, "settings.json")["mcpServers"])
            self.assertTrue(self.fleet.get(host, "settings.json")["mcpServers"]["kodus"]["transport"]["headers"][0]["valueRedacted"])

    def test_legacy_environment_name_in_sync_state_is_ignored_and_does_not_block_writes(self):
        self.seed_in_sync({"chatWidth": 900})
        names = {"max": "Max", "rex": "Rex", "ace": "Ace"}
        legacy_entry = {"hash": sync.digest("Europa"), "v": 1, "at": float(T0)}
        for host, env_name in names.items():
            self.fleet.edit(host, "settings.json", T0 + 50, environmentName=env_name)
            state_path = self.fleet.path(host, "fleet-sync-state.json")
            state = json.loads(state_path.read_text())
            state["settings.json"]["environmentName"] = legacy_entry
            state_path.write_text(json.dumps(state))
        rc, out = self.fleet.sync()
        self.assertEqual((rc, changes(out)), (0, []))
        for host, env_name in names.items():
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 900, "environmentName": env_name})

        self.fleet.edit("max", "settings.json", T0 + 200, chatWidth=1200)
        rc, out = self.fleet.sync(local="max")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("skipped:", out)
        for host, env_name in names.items():
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1200, "environmentName": env_name})

    def test_a_reset_mac_takes_the_fleet_values_and_cannot_overwrite_or_delete_them(self):
        self.seed_in_sync({"chatWidth": 900, "theme": "dark"})
        shutil.rmtree(self.fleet.home("max") / ".t3")
        self.fleet.put("max", "settings.json", {"chatWidth": 700}, time.time())
        rc, out = self.fleet.sync()
        self.assertEqual(rc, 0)
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 900, "theme": "dark"})
            self.assertEqual(self.fleet.get(host, "client-settings.json"), {"fontSizeCode": 13})

    def test_deleting_models_md_on_one_mac_removes_it_everywhere(self):
        for host in sync.FLEET:
            self.fleet.put(host, "models.md", "# defaults: 3\n", T0)
        self.seed_in_sync()
        self.fleet.path("rex", "models.md").unlink()
        rc, out = self.fleet.sync()
        self.assertEqual(changes(out), [
            "ace\tmodels.md\t(whole file)\tfrom rex",
            "max\tmodels.md\t(whole file)\tfrom rex",
        ])
        for host in sync.FLEET:
            self.assertIsNone(self.fleet.get(host, "models.md"))

    def test_a_mac_whose_clock_runs_10s_ahead_does_not_beat_a_later_edit(self):
        self.seed_in_sync()
        now = time.time()
        self.fleet.inject["ace", "read"] = CLOCK_10S_AHEAD
        self.fleet.edit("ace", "settings.json", now - 20 + 10, chatWidth=1100)  # real time now-20, on ace's clock
        self.fleet.edit("max", "settings.json", now - 15, chatWidth=1000)
        self.fleet.sync()
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1000})

    def test_a_stale_desktop_rewrite_of_an_old_value_is_reverted_not_spread(self):
        self.seed_in_sync()
        self.fleet.edit("max", "client-settings.json", T0 + 100, fontSizeCode=14)
        self.fleet.sync()
        self.fleet.put("rex", "client-settings.json", {"fontSizeCode": 13}, time.time() + 1)  # T3 on rex saves its old in-memory copy
        rc, out = self.fleet.sync()
        self.assertEqual(changes(out), ["rex\tclient-settings.json\tfontSizeCode\tfrom max"])
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "client-settings.json"), {"fontSizeCode": 14})

    def test_after_a_fresh_desktop_save_the_old_value_is_a_real_edit_again(self):
        self.seed_in_sync()
        self.fleet.edit("max", "client-settings.json", T0 + 100, fontSizeCode=14)
        self.fleet.sync()
        self.fleet.put("rex", "client-settings.json", {"fontSizeCode": 14}, time.time() + 1)  # T3 restarted and saved a fresh copy
        self.fleet.sync()
        self.fleet.put("rex", "client-settings.json", {"fontSizeCode": 13}, time.time() + 2)
        rc, out = self.fleet.sync()
        self.assertEqual(changes(out), [
            "ace\tclient-settings.json\tfontSizeCode\tfrom rex",
            "max\tclient-settings.json\tfontSizeCode\tfrom rex",
        ])
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "client-settings.json"), {"fontSizeCode": 13})

    def test_a_tie_is_broken_by_fleet_order_whichever_mac_runs(self):
        for local in sync.FLEET:
            with self.subTest(local=local):
                self.restart()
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

    def test_stale_desktop_values_of_two_keys_synced_in_turn_stay_reverted(self):
        old = {"fontSizeCode": 13, "voiceMicrophone": "old"}
        self.seed_in_sync(client=old)
        self.fleet.edit("max", "client-settings.json", T0 + 100, fontSizeCode=14)
        self.fleet.sync()
        self.fleet.edit("max", "client-settings.json", T0 + 200, voiceMicrophone="new")
        self.fleet.sync()
        self.fleet.sync()  # the write above wakes the LaunchAgent, which finds nothing to do
        for flush in (1, 2):
            self.fleet.put("rex", "client-settings.json", old, time.time() + flush)  # T3 on rex saves its old copy
            rc, out = self.fleet.sync()
            self.assertEqual(changes(out), [
                "rex\tclient-settings.json\tfontSizeCode\tfrom max",
                "rex\tclient-settings.json\tvoiceMicrophone\tfrom max",
            ])
            for host in sync.FLEET:
                self.assertEqual(self.fleet.get(host, "client-settings.json"), {"fontSizeCode": 14, "voiceMicrophone": "new"})

    def test_every_value_sync_replaced_on_a_desktop_stays_reverted(self):
        self.seed_in_sync()
        self.fleet.edit("max", "client-settings.json", T0 + 100, fontSizeCode=14)
        self.fleet.sync()
        self.fleet.edit("max", "client-settings.json", T0 + 200, fontSizeCode=15)
        self.fleet.sync()
        for flush in (1, 2):
            self.fleet.put("rex", "client-settings.json", {"fontSizeCode": 13}, time.time() + flush)
            rc, out = self.fleet.sync()
            self.assertEqual(changes(out), ["rex\tclient-settings.json\tfontSizeCode\tfrom max"])
            for host in sync.FLEET:
                self.assertEqual(self.fleet.get(host, "client-settings.json"), {"fontSizeCode": 15})

    def test_a_stale_desktop_flush_changes_nothing_while_the_mac_with_the_newest_version_sleeps(self):
        self.seed_in_sync()
        self.fleet.down = {"max"}
        self.fleet.edit("ace", "client-settings.json", T0 + 100, fontSizeCode=14)
        self.assertEqual(self.fleet.sync()[0], 0)  # ace and rex reach v2; 13 is stale on rex
        self.fleet.down = {"max", "ace"}
        self.fleet.put("rex", "client-settings.json", {"fontSizeCode": 13}, time.time() + 1)  # T3 on rex saves its old copy
        before = self.fleet.state("rex")
        self.fleet.write_calls.clear()
        self.assertEqual(self.fleet.sync(local="rex")[0], 0)
        self.assertEqual(self.fleet.write_calls, [])
        self.assertEqual(self.fleet.state("rex"), before)
        self.assertEqual(self.fleet.get("rex", "client-settings.json"), {"fontSizeCode": 13})
        self.fleet.down.clear()
        self.assertEqual(self.fleet.sync()[0], 0)
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "client-settings.json"), {"fontSizeCode": 14})

    def test_a_joining_mac_cannot_beat_a_stale_desktop_value_now_or_later(self):
        self.seed_in_sync()
        self.fleet.down = {"max"}
        self.fleet.edit("ace", "client-settings.json", T0 + 100, fontSizeCode=14)
        self.fleet.sync()
        self.fleet.down = {"ace"}
        self.fleet.put("rex", "client-settings.json", {"fontSizeCode": 13}, time.time() + 1)
        shutil.rmtree(self.fleet.home("max") / ".t3")
        self.fleet.put("max", "client-settings.json", {"fontSizeCode": 12}, time.time())
        rex_state = self.fleet.state("rex")["client-settings.json"]
        self.assertEqual(self.fleet.sync()[0], 0)
        self.assertEqual(self.fleet.state("rex")["client-settings.json"], rex_state)
        self.assertEqual(self.fleet.get("max", "client-settings.json"), {"fontSizeCode": 12})
        self.assertEqual(self.fleet.get("rex", "client-settings.json"), {"fontSizeCode": 13})
        self.fleet.down.clear()
        self.assertEqual(self.fleet.sync()[0], 0)
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "client-settings.json"), {"fontSizeCode": 14})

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


class ClockTest(FleetTestCase):
    """An edit made on top of the newest value wins; corrected clocks settle everything else."""

    def test_a_skewed_orchestrator_cannot_stop_a_later_edit_winning(self):
        for skew in (30, -30):
            for second in ("rex", "max"):
                with self.subTest(skew=skew, second_run_on=second):
                    self.restart()
                    self.seed_in_sync()
                    self.fleet.skew("rex", skew)
                    now = time.time()
                    self.fleet.edit("max", "settings.json", now - 20, chatWidth=1000)
                    self.fleet.sync(local="rex")
                    self.fleet.edit("ace", "settings.json", now - 10, chatWidth=1100)
                    self.fleet.sync(local=second)
                    for host in sync.FLEET:
                        self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1100})

    def test_an_offline_macs_edit_loses_if_older_and_wins_if_newer_whichever_mac_orchestrates(self):
        for skew in (30, -30):
            for ace_edit, winner in ((-30, 1000), (-10, 1100)):
                for second in ("rex", "max"):
                    with self.subTest(skew=skew, ace_edit=ace_edit, second_run_on=second):
                        self.restart()
                        self.seed_in_sync()
                        self.fleet.skew("rex", skew)
                        now = time.time()
                        self.fleet.down.add("ace")
                        self.fleet.edit("ace", "settings.json", now + ace_edit, chatWidth=1100)
                        self.fleet.edit("max", "settings.json", now - 20, chatWidth=1000)
                        self.assertEqual(self.fleet.sync(local="rex")[0], 0)
                        self.fleet.down.clear()
                        self.assertEqual(self.fleet.sync(local=second)[0], 0)
                        for host in sync.FLEET:
                            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": winner})

    def test_the_last_save_wins_however_many_versions_the_other_side_made_apart(self):
        """ace and max save while apart, one of them twice. Once they meet the later save wins, whether
        ace's last save synced alone or is still pending."""
        for ace_last in (False, True):
            for pending in (False, True):
                with self.subTest(ace_last=ace_last, pending=pending):
                    self.restart()
                    self.seed_in_sync()
                    now = time.time()

                    def save(host, width, ago, run=True):
                        self.fleet.edit(host, "settings.json", now - ago, chatWidth=width)
                        if run:
                            self.fleet.down = {"max", "rex"} if host == "ace" else {"ace"}
                            self.assertEqual(self.fleet.sync(local=host)[0], 0)

                    if ace_last:
                        save("max", 1150, 50)
                        save("max", 1200, 40)
                        save("ace", 1100, 20, run=not pending)
                    else:
                        save("ace", 1000, 50)
                        save("ace", 1100, 40, run=not pending)
                        save("max", 1200, 20)
                    self.fleet.down.clear()
                    self.assertEqual(self.fleet.sync()[0], 0)
                    for host in sync.FLEET:
                        self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1100 if ace_last else 1200})

    def test_macs_holding_the_same_value_keep_its_latest_save_time(self):
        """Apart from each other, max saves 1100, ace saves 1200, then rex saves 1100 last. max and
        rex meet first and must keep rex's later time, so 1100 still wins once ace reconnects."""
        self.seed_in_sync()
        now = time.time()

        def alone(host, width, ago):
            self.fleet.edit(host, "settings.json", now - ago, chatWidth=width)
            self.fleet.down = set(sync.FLEET) - {host}
            self.assertEqual(self.fleet.sync(local=host)[0], 0)

        alone("max", 1100, 50)
        alone("ace", 1200, 40)
        alone("rex", 1150, 35)
        alone("rex", 1100, 30)
        self.fleet.down = {"ace"}
        self.assertEqual(self.fleet.sync()[0], 0)
        self.fleet.down.clear()
        self.assertEqual(self.fleet.sync()[0], 0)
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1100})

    def test_a_slow_project_scan_does_not_shift_a_macs_edit_times(self):
        for ace_after_max, winner in ((1, 1100), (-1, 1000)):
            with self.subTest(ace_after_max=ace_after_max):
                self.restart()
                self.seed_in_sync()
                self.fleet.inject["ace", "read"] = SLOW_PROJECT_SCAN
                now = time.time()
                self.fleet.edit("max", "settings.json", now - 10, chatWidth=1000)
                self.fleet.edit("ace", "settings.json", now - 10 + ace_after_max, chatWidth=1100)
                self.fleet.sync()
                for host in sync.FLEET:
                    self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": winner})


    def test_versions_made_apart_are_settled_by_when_they_were_made_not_by_fleet_order(self):
        """ace deletes models.md offline and its own run records the deletion; max writes a new
        models.md while ace is away. Once they meet, the later of the two wins everywhere."""
        def max_writes_without_ace(at):
            self.fleet.down = {"ace"}
            self.fleet.put("max", "models.md", "# max\n", at)
            self.assertEqual(self.fleet.sync(local="max")[0], 0)

        for ace_deletes_first in (True, False):
            with self.subTest(ace_deletes_first=ace_deletes_first):
                self.restart()
                for host in sync.FLEET:
                    self.fleet.put(host, "models.md", "# defaults: 3\n", T0)
                self.seed_in_sync()
                if not ace_deletes_first:
                    max_writes_without_ace(T0 + 100)
                self.fleet.path("ace", "models.md").unlink()
                self.fleet.down = {"max", "rex"}
                self.assertEqual(self.fleet.sync(local="ace")[0], 0)  # ace's own LaunchAgent, alone
                recorded = self.fleet.state("ace")["models.md"][sync.WHOLE]
                self.assertEqual((recorded["hash"], recorded["v"]), (sync.digest(sync.MISSING), 2))
                if ace_deletes_first:
                    max_writes_without_ace(time.time())
                self.fleet.down.clear()
                self.assertEqual(self.fleet.sync()[0], 0)
                for host in sync.FLEET:
                    self.assertEqual(self.fleet.get(host, "models.md"), "# max\n" if ace_deletes_first else None)


class JoiningTest(FleetTestCase):
    def test_a_reset_mac_alone_writes_nothing_until_an_established_mac_answers(self):
        self.seed_in_sync({"chatWidth": 900, "theme": "dark"})
        shutil.rmtree(self.fleet.home("ace") / ".t3")
        self.fleet.put("ace", "settings.json", {"chatWidth": 700}, time.time())
        self.fleet.down |= {"max", "rex"}
        rc, out = self.fleet.sync(local="ace")
        self.assertEqual(rc, 0)
        self.assertEqual(self.fleet.write_calls, [])
        self.assertIn("settings.json: waiting for an established Mac", out)
        self.fleet.down.clear()
        self.assertEqual(self.fleet.sync(local="ace")[0], 0)
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 900, "theme": "dark"})

    def test_a_reset_mac_stays_joining_for_a_file_its_joining_run_skipped(self):
        self.seed_in_sync({"chatWidth": 900, "theme": "dark"})
        shutil.rmtree(self.fleet.home("ace") / ".t3")
        self.fleet.put("ace", "settings.json", {"chatWidth": 700}, time.time())
        self.fleet.before_write["ace"] = lambda: self.fleet.edit("ace", "settings.json", time.time() + 5, chatWidth=800)
        rc, out = self.fleet.sync()
        self.assertIn("ace\tsettings.json\tskipped: changed during sync, next run retries", out)
        self.fleet.sync()
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 900, "theme": "dark"})

    def test_the_first_run_waits_until_every_fleet_mac_answers(self):
        self.fleet.put("max", "settings.json", {"chatWidth": 900}, T0)
        self.fleet.put("rex", "settings.json", {"chatWidth": 1000}, T0 + 100)
        self.fleet.put("ace", "settings.json", {"chatWidth": 1100}, T0 + 200)
        self.fleet.down.add("max")
        rc, out = self.fleet.sync()
        self.assertEqual(rc, 0)
        self.assertEqual(self.fleet.write_calls, [])
        for file in sync.FILES:
            self.assertIn(f"{file}: waiting for an established Mac", out)
        self.fleet.down.clear()
        self.assertEqual(self.fleet.sync()[0], 0)
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 900})

    def test_a_reset_mac_cannot_add_keys_or_files_to_an_established_fleet(self):
        self.seed_in_sync()
        shutil.rmtree(self.fleet.home("ace") / ".t3")
        self.fleet.put("ace", "settings.json", {"chatWidth": 900, "aceOnly": 1}, time.time())
        self.fleet.put("ace", "keybindings.json", [{"key": "mod+k", "command": "x"}], time.time())
        self.fleet.put("ace", "models.md", "# ace\n", time.time())
        self.assertEqual(self.fleet.sync()[0], 0)
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 900})
            self.assertIsNone(self.fleet.get(host, "keybindings.json"))
            self.assertIsNone(self.fleet.get(host, "models.md"))


class FailureTest(FleetTestCase):
    def test_an_unreachable_mac_is_skipped_while_the_others_converge(self):
        self.seed_in_sync()
        self.fleet.down.add("ace")
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        rc, out = self.fleet.sync()
        self.assertEqual(rc, 0)
        self.assertIn("ace\tunreachable or failed: ssh: connect to host ace: Operation timed out", out)
        self.assertEqual(self.fleet.get("rex", "settings.json"), {"chatWidth": 1200})
        self.assertEqual(self.fleet.get("ace", "settings.json"), {"chatWidth": 900})
        self.fleet.down.clear()
        rc, out = self.fleet.sync()
        self.assertEqual((rc, changes(out)), (0, ["ace\tsettings.json\tchatWidth\tfrom max"]))

    def test_a_missing_ssh_binary_is_a_hard_failure(self):
        self.seed_in_sync()
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        real_run = self.fleet.run_on

        def run_on(host, src, local):
            if host == "ace" and not local:
                raise FileNotFoundError(2, "No such file or directory", "ssh")
            return real_run(host, src, local)

        self.fleet.run_on = run_on  # type: ignore[method-assign]
        rc, out = self.fleet.sync()
        self.assertEqual(rc, 1)
        self.assertIn("ace\tunreachable or failed:", out)
        self.assertIn("ssh", out)

    def test_a_local_helper_timeout_is_a_hard_failure(self):
        self.seed_in_sync()
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        real_run = self.fleet.run_on

        def run_on(host, src, local):
            if host == "rex" and local:
                raise subprocess.TimeoutExpired(cmd=["python3"], timeout=120)
            return real_run(host, src, local)

        self.fleet.run_on = run_on  # type: ignore[method-assign]
        rc, out = self.fleet.sync(local="rex")
        self.assertEqual(rc, 1)
        self.assertIn("rex\tunreachable or failed:", out)

    def test_ssh_disconnect_markers_are_soft_failures(self):
        self.seed_in_sync()
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        real_run = self.fleet.run_on

        def run_on(host, src, local):
            if host == "ace" and not local:
                return subprocess.CompletedProcess(
                    [host], 255, "", "ssh: Connection closed by remote host"
                )
            return real_run(host, src, local)

        self.fleet.run_on = run_on  # type: ignore[method-assign]
        rc, out = self.fleet.sync()
        self.assertEqual(rc, 0)
        self.assertIn("ace\tunreachable or failed: ssh: Connection closed by remote host", out)
        self.assertEqual(self.fleet.get("rex", "settings.json"), {"chatWidth": 1200})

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


    def test_a_t3_save_while_sync_stages_the_same_file_survives_and_the_file_is_skipped(self):
        self.seed_in_sync()
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        ace_state = self.fleet.state("ace")["settings.json"]
        self.fleet.inject["ace", "write"] = T3_SAVES_SETTINGS_WHILE_SYNC_STAGES_IT
        rc, out = self.fleet.sync()
        self.assertIn("ace\tsettings.json\tskipped: changed during sync, next run retries", out)
        self.assertNotIn("ace\tsettings.json\tchatWidth\tfrom max", out)
        self.assertEqual(self.fleet.get("ace", "settings.json"), {"chatWidth": 900, "theme": "ace-theme"})
        self.assertEqual(self.fleet.state("ace")["settings.json"], ace_state)
        self.assertEqual([p.name for p in self.fleet.path("ace", "settings.json").parent.glob("*.sync-*")], [])
        del self.fleet.inject["ace", "write"]
        self.fleet.sync()
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1200, "theme": "ace-theme"})

    def test_a_settings_file_edited_while_another_is_written_is_not_overwritten(self):
        self.seed_in_sync()
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        self.fleet.edit("max", "client-settings.json", T0 + 100, fontSizeCode=14)
        self.fleet.inject["ace", "write"] = T3_EDITS_CLIENT_SETTINGS_MID_WRITE
        rc, out = self.fleet.sync()
        self.assertIn("ace\tclient-settings.json\tskipped: changed during sync, next run retries", out)
        self.assertEqual(self.fleet.get("ace", "client-settings.json"), {"fontSizeCode": 13, "voiceMicrophone": "ace-mic"})
        del self.fleet.inject["ace", "write"]
        self.fleet.sync()
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1200})
            self.assertEqual(self.fleet.get(host, "client-settings.json"), {"fontSizeCode": 14, "voiceMicrophone": "ace-mic"})

    def test_a_crash_between_the_settings_write_and_the_state_write_keeps_the_winning_value(self):
        self.seed_in_sync()
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        self.fleet.edit("rex", "settings.json", T0 + 200, theme="light")
        self.fleet.inject["rex", "write"] = CRASH_ON_SECOND_WRITE
        rc, out = self.fleet.sync()
        self.assertEqual(rc, 1)
        self.assertIn("rex\twrite failed: simulated crash", out)
        del self.fleet.inject["rex", "write"]
        self.assertEqual(self.fleet.sync()[0], 0)
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1200, "theme": "light"})
        self.assertEqual(changes(self.fleet.sync()[1]), [])


class ConcurrencyTest(FleetTestCase):
    def test_two_orchestrators_writing_one_mac_at_once_land_one_write(self):
        self.seed_in_sync()
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        self.fleet.inject["rex", "write"] = SLOW_SETTINGS_WRITE
        self.fleet.gates["rex"] = threading.Barrier(2, timeout=30).wait
        buf = io.StringIO()
        with patch.object(sync, "run_on", side_effect=self.fleet.run_on), patch("sys.stdout", buf):
            threads = [threading.Thread(target=sync.sync_locked, args=(local, [h for h in sync.FLEET if h != local], True))
                       for local in ("max", "ace")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        out = buf.getvalue()
        self.assertEqual(out.count("rex\tsettings.json\tchatWidth\tfrom max"), 1, out)
        self.assertEqual(out.count("rex\tsettings.json\tskipped: changed during sync, next run retries"), 1, out)
        del self.fleet.inject["rex", "write"], self.fleet.gates["rex"]
        self.assertEqual(self.fleet.sync()[0], 0)
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1200})
        self.assertEqual(changes(self.fleet.sync()[1]), [])

    def test_a_read_during_a_write_sees_the_file_and_state_together(self):
        self.seed_in_sync()
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        self.fleet.inject["rex", "write"] = PAUSE_AFTER_FIRST_WRITE
        marker = self.fleet.home("rex") / "mid-write"
        with patch.object(sync, "run_on", side_effect=self.fleet.run_on), patch("sys.stdout", io.StringIO()):
            writer = threading.Thread(target=sync.sync_locked, args=("max", ["rex"], True))
            writer.start()
            deadline = time.time() + 30
            while not marker.exists() and time.time() < deadline:
                time.sleep(0.02)
            raw = sync.call("rex", False, "read_host()")
            writer.join()
        self.assertTrue(marker.exists())
        on_disk = json.loads(raw["files"]["settings.json"]["text"])["chatWidth"]
        self.assertEqual(raw["state"]["settings.json"]["chatWidth"]["hash"], sync.digest(on_disk))


class ProjectOverrideTest(FleetTestCase):
    def add_project(self, host: str, pid: str, remote, parent: str = "Projects"):
        repo = self.fleet.home(host) / parent / pid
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


    def molt_fleet(self):
        molt = "https://github.com/Artic0din/Molt.git"
        for host in sync.FLEET:
            self.add_project(host, f"{host[0]}-molt", molt)
            self.fleet.put(host, "settings.json", {
                "chatWidth": 900,
                "projectSettingsOverrides": {f"{host[0]}-molt": {"defaultAutoPull": False}},
            }, T0)
        self.assertEqual(self.fleet.sync()[0], 0)

    def test_a_failed_project_probe_does_not_let_a_stale_override_win_later(self):
        self.molt_fleet()
        self.fleet.edit("max", "settings.json", T0 + 200, projectSettingsOverrides={"m-molt": {"defaultAutoPull": True}})
        self.fleet.edit("ace", "settings.json", T0 + 300, chatWidth=1000)
        self.fleet.inject["ace", "read"] = "project_rows = lambda: []"
        self.fleet.sync()
        del self.fleet.inject["ace", "read"]
        self.fleet.sync()
        for host in sync.FLEET:
            self.assertEqual(self.fleet.get(host, "settings.json"), {
                "chatWidth": 1000,
                "projectSettingsOverrides": {f"{host[0]}-molt": {"defaultAutoPull": True}},
            })

    def test_a_malformed_project_group_skips_that_mac_instead_of_deleting_overrides(self):
        self.molt_fleet()
        self.fleet.edit("ace", "settings.json", T0 + 200, projectSettingsOverrides=["not", "an", "object"])
        rc, out = self.fleet.sync()
        self.assertEqual(rc, 1)
        self.assertIn("ace\tunreachable or failed: settings.json projectSettingsOverrides is not a JSON object", out)
        for host in ("max", "rex"):
            self.assertEqual(self.fleet.get(host, "settings.json")["projectSettingsOverrides"],
                             {f"{host[0]}-molt": {"defaultAutoPull": False}})

    def test_a_rebound_project_id_joins_then_takes_the_fleet_override(self):
        molt = "https://github.com/Artic0din/Molt.git"
        old, new = {"defaultAutoPull": True}, {"defaultAutoPull": False}
        for matching in (False, True):  # the new checkout has no override, or one equal to the synced one
            with self.subTest(matching=matching):
                self.restart()
                for host in sync.FLEET:
                    pid = f"{host[0]}-molt"
                    self.add_project(host, pid, molt, "worktrees/molt" if host == "ace" else "Projects")
                    self.fleet.put(host, "settings.json", {"projectSettingsOverrides": {pid: old}}, T0)
                self.assertEqual(self.fleet.sync()[0], 0)
                self.add_project("ace", "a-primary", molt)  # the Molt key now resolves to a primary checkout
                if matching:
                    self.fleet.edit("ace", "settings.json", T0, projectSettingsOverrides={"a-molt": old, "a-primary": old})
                ace_state = self.fleet.state("ace")
                self.fleet.down = {"max", "rex"}
                self.fleet.sync(local="ace")
                self.assertEqual(self.fleet.state("ace"), ace_state)  # nothing recorded under a-primary yet
                self.fleet.down = {"ace"}
                self.fleet.edit("max", "settings.json", T0 + 100, projectSettingsOverrides={"m-molt": new})
                self.fleet.sync(local="max")
                self.fleet.down.clear()
                self.assertEqual(self.fleet.sync()[0], 0)
                self.assertEqual(self.fleet.get("ace", "settings.json"),
                                 {"projectSettingsOverrides": {"a-molt": old, "a-primary": new}})
                for host in ("max", "rex"):
                    self.assertEqual(self.fleet.get(host, "settings.json"), {"projectSettingsOverrides": {f"{host[0]}-molt": new}})
                self.assertEqual(changes(self.fleet.sync()[1]), [])

    def test_one_project_whose_git_times_out_does_not_hide_the_others(self):
        self.molt_fleet()
        self.add_project("ace", "a-bad", "https://github.com/Artic0din/bad.git")
        self.fleet.inject["ace", "read"] = '''
_real_git = git
def git(root, *args):
    if root.endswith("a-bad"):
        raise subprocess.TimeoutExpired("git", 5)
    return _real_git(root, *args)
'''
        self.fleet.edit("max", "settings.json", T0 + 200, projectSettingsOverrides={"m-molt": {"defaultAutoPull": True}})
        rc, out = self.fleet.sync(apply=False)
        self.assertIn("ace\tsettings.json\tprojectSettingsOverrides/github.com/artic0din/molt\tfrom max", out)


class HelpersTest(unittest.TestCase):
    def test_a_bonjour_suffix_is_stripped_from_the_local_host_name(self):
        with patch.object(sync.sys, "platform", "darwin"), \
             patch.object(sync.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "Rex-2\n", "")):
            self.assertEqual(sync.local_host(), "rex")

    def test_a_mac_outside_the_fleet_without_host_args_exits_with_an_error(self):
        err = io.StringIO()
        with patch.object(sync.sys, "platform", "darwin"), \
             patch.object(sync.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "MacBook-Pro\n", "")), \
             patch.object(sync, "sync") as run_sync, patch("sys.stderr", err):
            self.assertEqual(sync.main([]), 2)
        run_sync.assert_not_called()
        self.assertIn("macbook-pro", err.getvalue())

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

    def test_an_unreadable_server_runtime_file_does_not_stop_that_mac_syncing(self):
        self.seed_in_sync()
        self.fleet.path("ace", "server-runtime.json").mkdir()
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        rc, out = self.fleet.sync()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.fleet.get("ace", "settings.json"), {"chatWidth": 1200})

    def test_install_without_hosts_runs_apply_with_no_hosts_and_watches_every_synced_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(sync.sys, "platform", "darwin"), \
                 patch.object(sync, "LOGS", Path(tmp) / "logs"), \
                 patch.dict(os.environ, {
                     "T3_SETTINGS_SYNC_LAUNCH_AGENTS": tmp,
                     "T3_SETTINGS_SYNC_NO_LAUNCHCTL": "1",
                     "XDG_CONFIG_HOME": f"{tmp}/xdg",
                 }):
                buf = io.StringIO()
                with patch("sys.stdout", buf):
                    rc = sync.install([])
            self.assertEqual(rc, 0)
            with (Path(tmp) / f"{sync.LABEL}.plist").open("rb") as handle:
                plist = plistlib.load(handle)
            self.assertEqual(plist["ProgramArguments"][-1], "--apply")
            userdata = Path.home() / ".t3/userdata"
            self.assertEqual(plist["WatchPaths"], [
                *(str(userdata / name) for name in ("settings.json", "client-settings.json", "keybindings.json")),
                f"{tmp}/xdg/t3-pstack/models.md",
            ])
            self.assertEqual(plist["EnvironmentVariables"], {"XDG_CONFIG_HOME": f"{tmp}/xdg"})


class LinuxFleetTest(FleetTestCase):
    FLEET_HOSTS = ("max", "rex", "ace", "docker-box")

    def setUp(self):
        super().setUp()
        self.fleet.platforms["docker-box"] = "linux"

    def test_linux_host_joins_keeps_identity_and_paths_and_skips_client_settings(self):
        macs = ("max", "rex", "ace")
        for host in macs:
            self.fleet.put(host, "settings.json", {
                "environmentName": host.title(),
                "environmentIcon": "mac",
                "addProjectBaseDirectory": "/Users/ryanfoyle/Projects",
                "worktreesDirectory": "/Users/ryanfoyle/worktrees",
                "previousWorktreesDirectories": ["/Users/ryanfoyle/old"],
                "chatWidth": 900,
            }, T0)
            self.fleet.put(host, "client-settings.json", {"fontSizeCode": 13}, T0)
        # Establish the 3 Macs first, as in the real fleet before Io joined.
        with patch.object(sync, "FLEET", macs):
            rc, out = self.fleet.sync(local="max", peers=["rex", "ace"])
            self.assertEqual((rc, changes(out)), (0, []))

        # Now docker-box (Linux) joins with its own identity, Linux path, and no client-settings.json.
        self.fleet.put("docker-box", "settings.json", {
            "environmentName": "Io",
            "environmentIcon": "linux",
            "worktreesDirectory": "/home/ryan/worktrees",
            "chatWidth": 700,
        }, T0 + 10)
        rc, out = self.fleet.sync(local="max")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.fleet.get("docker-box", "settings.json"), {
            "environmentName": "Io",
            "environmentIcon": "linux",
            "worktreesDirectory": "/home/ryan/worktrees",
            "chatWidth": 900,
        })
        self.assertIsNone(self.fleet.get("docker-box", "client-settings.json"))
        self.assertNotIn("client-settings.json", self.fleet.state("docker-box"))
        for host in macs:
            self.assertEqual(self.fleet.get(host, "settings.json")["environmentIcon"], "mac")
            self.assertEqual(self.fleet.get(host, "settings.json")["worktreesDirectory"], "/Users/ryanfoyle/worktrees")
            self.assertEqual(self.fleet.get(host, "client-settings.json"), {"fontSizeCode": 13})

        # An edit on docker-box syncs to all three Macs, while client-settings edits stay on Macs only.
        self.fleet.edit("docker-box", "settings.json", T0 + 200, chatWidth=1100)
        self.fleet.edit("max", "client-settings.json", T0 + 200, fontSizeCode=15)
        rc, out = self.fleet.sync(local="docker-box")
        self.assertEqual(rc, 0, out)
        for host in self.FLEET_HOSTS:
            self.assertEqual(self.fleet.get(host, "settings.json")["chatWidth"], 1100)
        for host in macs:
            self.assertEqual(self.fleet.get(host, "client-settings.json"), {"fontSizeCode": 15})
        self.assertIsNone(self.fleet.get("docker-box", "client-settings.json"))

    def test_offline_linux_host_does_not_block_macs_and_catches_up_later(self):
        macs = ("max", "rex", "ace")
        for host in self.FLEET_HOSTS:
            self.fleet.put(host, "settings.json", {"chatWidth": 900}, T0)
            if host in macs:
                self.fleet.put(host, "client-settings.json", {"fontSizeCode": 13}, T0)
        rc, out = self.fleet.sync(local="max")
        self.assertEqual((rc, changes(out)), (0, []))

        self.fleet.down.add("docker-box")
        self.fleet.edit("max", "settings.json", T0 + 100, chatWidth=1200)
        self.fleet.edit("max", "client-settings.json", T0 + 100, fontSizeCode=16)
        rc, out = self.fleet.sync(local="max")
        self.assertEqual(rc, 0)
        for host in macs:
            self.assertEqual(self.fleet.get(host, "settings.json"), {"chatWidth": 1200})
            self.assertEqual(self.fleet.get(host, "client-settings.json"), {"fontSizeCode": 16})

        self.fleet.down.clear()
        rc, out = self.fleet.sync(local="docker-box")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.fleet.get("docker-box", "settings.json"), {"chatWidth": 1200})
        self.assertIsNone(self.fleet.get("docker-box", "client-settings.json"))

    def test_local_host_uses_short_hostname_on_linux(self):
        with patch.object(sync.sys, "platform", "linux"), \
             patch.object(sync.socket, "gethostname", return_value="docker-box.local"):
            self.assertEqual(sync.local_host(), "docker-box")

    def test_install_on_linux_writes_systemd_units_without_client_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(sync.sys, "platform", "linux"), \
                 patch.object(sync, "LOGS", Path(tmp) / "logs"), \
                 patch.dict(os.environ, {
                     "T3_SETTINGS_SYNC_SYSTEMD_DIR": tmp,
                     "T3_SETTINGS_SYNC_NO_LAUNCHCTL": "1",
                     "XDG_CONFIG_HOME": f"{tmp}/xdg",
                 }):
                buf = io.StringIO()
                with patch("sys.stdout", buf):
                    rc = sync.install([])
            self.assertEqual(rc, 0)
            service = (Path(tmp) / f"{sync.SYSTEMD_UNIT}.service").read_text()
            path_unit = (Path(tmp) / f"{sync.SYSTEMD_UNIT}.path").read_text()
            timer = (Path(tmp) / f"{sync.SYSTEMD_UNIT}.timer").read_text()
            expected_exec = f"ExecStart=/usr/bin/python3 -I {sync.systemd_quote(str((HERE / 't3-settings-sync').resolve()))} --apply"
            self.assertIn(expected_exec, service.splitlines())
            self.assertIn(f"Environment={sync.systemd_quote(f'XDG_CONFIG_HOME={tmp}/xdg')}", service.splitlines())
            self.assertIn("settings.json", path_unit)
            self.assertIn("keybindings.json", path_unit)
            self.assertIn(f"{tmp}/xdg/t3-pstack/models.md", path_unit)
            self.assertNotIn("client-settings.json", path_unit)
            self.assertIn("OnUnitActiveSec=900s", timer)


if __name__ == "__main__":
    unittest.main()
