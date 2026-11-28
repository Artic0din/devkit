#!/usr/bin/env python3
"""Offline tests for scripts/t3-settings-sync: merge rules, project override mapping, models.md, and skew."""

import importlib.util
from importlib.machinery import SourceFileLoader
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_loader = SourceFileLoader("t3_settings_sync", str(HERE / "t3-settings-sync"))
sync = importlib.util.module_from_spec(importlib.util.spec_from_loader(_loader.name, _loader))
_loader.exec_module(sync)


class MergeTest(unittest.TestCase):
    def test_master_wins_shared_keys_and_target_keeps_local_keys(self):
        master = {"chatWidth": 900, "providerInstances": {"codex": {}, "max-only": {}}, "worktreesDirectory": "/m"}
        target = {"chatWidth": 700, "providerInstances": {"codex": {}}, "worktreesDirectory": "/t"}
        self.assertEqual(
            sync.merge("settings.json", master, target),
            {"chatWidth": 900, "providerInstances": {"codex": {}}, "worktreesDirectory": "/t"},
        )

    def test_key_reset_on_master_is_removed_on_target(self):
        merged = sync.merge("settings.json", {"a": 1}, {"a": 2, "threadTitleInstructions": "old"})
        self.assertEqual(merged, {"a": 1})

    def test_local_key_absent_on_target_is_not_copied(self):
        merged = sync.merge("client-settings.json", {"voiceMicrophone": "max mic", "x": 1}, {})
        self.assertEqual(merged, {"x": 1})

    def test_model_selection_for_missing_instance_keeps_target_value(self):
        master = {
            "providerInstances": {"codex": {}, "acp": {}},
            "defaultModelSelection": {"instanceId": "acp", "model": "m"},
            "textGenerationModelSelection": {"instanceId": "codex", "model": "c"},
        }
        master["providerInstances"]["acp"] = {"driver": "acpRegistry"}
        target = {"providerInstances": {}, "defaultModelSelection": {"instanceId": "codex", "model": "t"}}
        merged = sync.merge("settings.json", master, target)
        self.assertEqual(merged["defaultModelSelection"], {"instanceId": "codex", "model": "t"})
        self.assertEqual(merged["textGenerationModelSelection"], {"instanceId": "codex", "model": "c"})

    def test_target_text_generators_are_kept_with_selections_that_use_them(self):
        master = {"textGenerators": {"m": {}}, "textGenerationModelSelection": {"instanceId": "m"}}
        target = {"textGenerators": {"t": {}}, "textGenerationModelSelection": {"instanceId": "t"}}
        self.assertEqual(sync.merge("settings.json", master, target), target)

    def test_registry_provider_and_its_model_selection_sync_without_local_config(self):
        selection = {"instanceId": "acpRegistry_github_copilot", "model": "gpt"}
        master = {
            "providerInstances": {
                "acpRegistry_github_copilot": {
                    "driver": "acpRegistry",
                    "enabled": True,
                    "config": {
                        "agentId": "github-copilot-cli",
                        "distribution": "auto",
                        "commandPath": "/max/bin/copilot",
                        "commandArgs": ["local-only"],
                    },
                },
                "local-acp": {"driver": "acpRegistry", "config": {
                    "source": "local", "agentId": "local", "commandPath": "/max/bin/local",
                }},
            },
            "defaultModelSelection": selection,
        }
        target = {"providerInstances": {"cursor": {"driver": "cursor"}}}
        expected_instances = {
            **target["providerInstances"],
            "acpRegistry_github_copilot": {
                "driver": "acpRegistry",
                "enabled": True,
                "config": {"agentId": "github-copilot-cli", "distribution": "auto"},
            },
        }
        merged = sync.merge("settings.json", master, target)
        self.assertEqual(merged["providerInstances"], expected_instances)
        self.assertEqual(merged["defaultModelSelection"], selection)
        self.assertEqual(sync.merge("settings.json", master, merged), merged)

    def test_registry_sync_keeps_target_overrides_and_other_instances(self):
        master = {"providerInstances": {
            "devin": {"driver": "acpRegistry", "enabled": False, "config": {"agentId": "devin"}},
            "collision": {"driver": "acpRegistry", "enabled": False, "config": {"agentId": "devin"}},
        }}
        target = {"providerInstances": {
            "devin": {"driver": "acpRegistry", "enabled": True, "config": {
                "agentId": "devin", "commandPath": "/ace/bin/devin", "distribution": "binary",
            }},
            "collision": {"driver": "acpRegistry", "config": {
                "source": "local", "agentId": "devin", "commandPath": "/ace/bin/local",
            }},
            "target-only": {"driver": "codex"},
        }}
        expected = {**target["providerInstances"], "devin": {
            **target["providerInstances"]["devin"], "enabled": False,
        }}
        self.assertEqual(sync.merge("settings.json", master, target)["providerInstances"], expected)

    def test_registry_sync_uses_effective_enabled_state(self):
        def instance(config_enabled):
            return {"driver": "acpRegistry", "enabled": True, "config": {
                "agentId": "devin", "enabled": config_enabled, "commandPath": "/local/bin/devin",
            }}

        disabled = {"providerInstances": {"devin": instance(False)}}
        enabled = {"providerInstances": {"devin": instance(True)}}
        added = sync.merge("settings.json", disabled, {})["providerInstances"]["devin"]
        self.assertFalse(added["enabled"])
        merged = sync.merge("settings.json", enabled, disabled)["providerInstances"]["devin"]
        self.assertTrue(merged["enabled"])
        self.assertIsNot(merged["config"].get("enabled"), False)
        self.assertEqual(merged["config"]["commandPath"], "/local/bin/devin")

    def test_disabled_registry_selection_keeps_working_target_default(self):
        master = {
            "providerInstances": {"devin": {
                "driver": "acpRegistry", "config": {"agentId": "devin", "enabled": False},
            }},
            "defaultModelSelection": {"instanceId": "devin", "model": "devin"},
        }
        target = {"defaultModelSelection": {"instanceId": "codex", "model": "gpt"}}
        merged = sync.merge("settings.json", master, target)
        self.assertFalse(merged["providerInstances"]["devin"]["enabled"])
        self.assertEqual(merged["defaultModelSelection"], target["defaultModelSelection"])

        target = {
            "providerInstances": {"devin": {
                "driver": "acpRegistry", "enabled": True, "config": {"agentId": "devin"},
            }},
            "defaultModelSelection": {"instanceId": "devin", "model": "devin"},
        }
        merged = sync.merge("settings.json", master, target)
        self.assertFalse(merged["providerInstances"]["devin"]["enabled"])
        self.assertNotIn("defaultModelSelection", merged)

    def test_existing_registry_agent_under_a_different_id_keeps_local_identity(self):
        master = {
            "providerInstances": {"devin": {
                "driver": "acpRegistry", "enabled": True, "config": {"agentId": "devin"},
            }},
            "defaultModelSelection": {"instanceId": "devin", "model": "source-model"},
        }
        target = {
            "providerInstances": {"local-devin": {
                "driver": "acpRegistry", "enabled": True,
                "config": {"agentId": "devin", "commandPath": "/local/bin/devin"},
            }},
            "defaultModelSelection": {"instanceId": "local-devin", "model": "local-model"},
        }
        self.assertEqual(sync.merge("settings.json", master, target), target)

    def test_distinct_master_instances_of_the_same_agent_both_sync(self):
        master = {"providerInstances": {
            "devin-old": {"driver": "acpRegistry", "enabled": False, "config": {"agentId": "devin"}},
            "devin-current": {"driver": "acpRegistry", "enabled": True, "config": {"agentId": "devin"}},
        }}
        target = {"providerInstances": {"devin-old": master["providerInstances"]["devin-old"]}}
        self.assertEqual(sync.merge("settings.json", master, {})["providerInstances"], master["providerInstances"])
        self.assertEqual(sync.merge("settings.json", master, target)["providerInstances"], master["providerInstances"])

    def test_single_registry_alias_syncs_enabled_state_without_replacing_its_config(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                master = {"providerInstances": {"devin": {
                    "driver": "acpRegistry", "enabled": enabled,
                    "config": {"agentId": "devin"},
                }}}
                local_config = {"agentId": "devin", "commandPath": "/local/bin/devin"}
                target = {"providerInstances": {"local-devin": {
                    "driver": "acpRegistry", "enabled": not enabled, "config": local_config,
                }}}
                merged = sync.merge("settings.json", master, target)
                self.assertEqual(merged["providerInstances"], {"local-devin": {
                    "driver": "acpRegistry", "enabled": enabled, "config": local_config,
                }})

    def test_text_generator_selection_works_alongside_disabled_registry_instance(self):
        selection = {"instanceId": "devin", "model": "text-model"}
        master = {"textGenerationModelSelection": selection, "defaultModelSelection": selection}
        target = {
            "textGenerators": {"devin": {}},
            "defaultModelSelection": {"instanceId": "codex", "model": "gpt"},
            "providerInstances": {"devin": {
                "driver": "acpRegistry", "enabled": False, "config": {"agentId": "devin"},
            }},
        }
        merged = sync.merge("settings.json", master, target)
        self.assertEqual(merged["textGenerationModelSelection"], selection)
        self.assertEqual(merged["defaultModelSelection"], target["defaultModelSelection"])

    def test_malformed_fallback_instance_id_is_ignored(self):
        master = {
            "providerInstances": {"local": {"driver": "acpRegistry", "config": {"source": "local"}}},
            "defaultModelSelection": {"instanceId": "local", "model": "model"},
        }
        for invalid_id in ([], {}):
            with self.subTest(instance_id=invalid_id):
                target = {"defaultModelSelection": {"instanceId": invalid_id, "model": "model"}}
                self.assertNotIn("defaultModelSelection", sync.merge("settings.json", master, target))

    def test_configured_provider_selection_does_not_switch_to_a_same_id_generator(self):
        selection = {"instanceId": "devin", "model": "provider-model"}
        provider = {"driver": "acpRegistry", "config": {"agentId": "devin"}}
        master = {"providerInstances": {"devin": provider}, "textGenerationModelSelection": selection}
        working = {"instanceId": "codex", "model": "working-model"}
        target = {"providerInstances": {"devin": provider}, "textGenerators": {"devin": {}},
                  "textGenerationModelSelection": working}
        merged = sync.merge("settings.json", master, target)
        self.assertEqual(merged["textGenerationModelSelection"], working)

    def test_generator_only_id_does_not_override_default_chat_model(self):
        master = {"textGenerators": {"writer": {}},
                  "defaultModelSelection": {"instanceId": "writer", "model": "model"}}
        target = {"defaultModelSelection": {"instanceId": "codex", "model": "model"}}
        self.assertEqual(sync.merge("settings.json", master, target), target)

    def test_builtin_chat_id_keeps_working_when_generator_shares_the_id(self):
        selection = {"instanceId": "codex", "model": "gpt"}
        master = {"textGenerators": {"codex": {}}, "defaultModelSelection": selection}
        target = {"defaultModelSelection": {"instanceId": "claudeAgent", "model": "sonnet"}}
        merged = sync.merge("settings.json", master, target)
        self.assertEqual(merged["defaultModelSelection"], selection)

    def test_keybindings_array_is_copied_whole(self):
        self.assertEqual(sync.merge("keybindings.json", [{"key": "mod+k"}], [{"key": "x"}]), [{"key": "mod+k"}])

    def test_changed_keys_lists_only_differences(self):
        self.assertEqual(sync.changed_keys({"a": 1, "b": 2}, {"a": 1, "b": 3, "c": 4}), ["b", "c"])
        self.assertEqual(sync.changed_keys(None, {"a": 1}), ["(whole file)"])
        self.assertEqual(sync.changed_keys({}, {"a": None}), ["a"])
        self.assertEqual(sync.changed_keys({"a": None}, {}), ["a"])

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

    def test_project_overrides_sync_across_host_project_ids_by_canonical_key(self):
        scripts = [{"id": "setup", "name": "Setup", "command": "uv sync", "icon": "configure", "runOnWorktreeCreate": True}]
        master = {
            "providerInstances": {"local": {"driver": "acpRegistry", "config": {"source": "local"}}},
            "projectScriptOverrides": {"m-molt": scripts, "m-unmapped": [{"id": "x"}]},
            "projectSettingsOverrides": {
                "m-molt": {
                    "defaultAutoPull": True,
                    "defaultModelSelection": {"instanceId": "codex", "model": "gpt-6.2-sol"},
                    "reviewGuideModelSelection": {"instanceId": "local", "model": "local-only"},
                },
            },
        }
        target = {
            "projectScriptOverrides": {"t-keep": [{"id": "local-script"}]},
            "projectSettingsOverrides": {
                "t-molt": {
                    "enableAgentDeviceAccess": True,
                    "reviewGuideModelSelection": {"instanceId": "claudeAgent", "model": "claude-opus-5-5"},
                },
                "t-keep": {"defaultAutoPull": False},
            },
        }
        merged = sync.merge(
            "settings.json",
            master,
            target,
            {"github.com/artic0din/molt": "m-molt"},
            {"github.com/artic0din/molt": "t-molt"},
        )
        self.assertEqual(merged["projectScriptOverrides"], {"t-keep": [{"id": "local-script"}], "t-molt": scripts})
        self.assertEqual(
            merged["projectSettingsOverrides"]["t-molt"],
            {
                "enableAgentDeviceAccess": True,
                "defaultAutoPull": True,
                "defaultModelSelection": {"instanceId": "codex", "model": "gpt-6.2-sol"},
                "reviewGuideModelSelection": {"instanceId": "claudeAgent", "model": "claude-opus-5-5"},
            },
        )
        self.assertEqual(merged["projectSettingsOverrides"]["t-keep"], {"defaultAutoPull": False})


class SyncAndInstallTest(unittest.TestCase):
    def test_sync_transfers_models_md_and_reports_server_version_skew(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            userdata = tmp_path / "userdata"
            userdata.mkdir()
            (userdata / "settings.json").write_text('{"chatWidth": 900}\n')
            (userdata / "server-runtime.json").write_text('{"serverVersion": "0.1.14-nightly.5385"}\n')
            xdg = tmp_path / "xdg"
            models_file = xdg / "t3-pstack" / "models.md"
            models_file.parent.mkdir(parents=True)
            models_file.write_text("# defaults: 3\nswarm workers: codex/gpt-6-luna reasoningEffort=high\n")

            remote_files = {
                ("ace", ".t3/userdata/settings.json"): '{"chatWidth": 900}\n',
                ("ace", sync.REMOTE_PSTACK_MODELS): "old models\n",
                ("ace", ".t3/userdata/server-runtime.json"): '{"serverVersion": "0.1.13-nightly.5000"}\n',
            }
            written: dict[tuple[str, str], str] = {}

            def fake_read_raw(host: str, path: str):
                return remote_files.get((host, path))

            def fake_write_raw(host: str, path: str, body: str):
                written[(host, path)] = body

            buf = io.StringIO()
            with patch.object(sync, "USERDATA", userdata), \
                 patch.object(sync, "LOGS", tmp_path / "logs"), \
                 patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}), \
                 patch.object(sync, "probe_local_projects", return_value={}), \
                 patch.object(sync, "read_remote_raw", side_effect=fake_read_raw), \
                 patch.object(sync, "write_remote_raw", side_effect=fake_write_raw), \
                 patch("sys.stdout", buf):
                rc = sync.sync(["ace"], apply=True)
            self.assertEqual(rc, 0)
            self.assertEqual(written[("ace", sync.REMOTE_PSTACK_MODELS)], models_file.read_text())
            self.assertIn("ace\tmodels.md\tupdated 1: (whole file)", buf.getvalue())
            self.assertIn("version skew: master=0.1.14-nightly.5385 ace=0.1.13-nightly.5000", buf.getvalue())

    def test_install_writes_valid_watching_launch_agent_including_models_md(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                **os.environ,
                "T3_SETTINGS_SYNC_LAUNCH_AGENTS": tmp,
                "T3_SETTINGS_SYNC_LOG_DIR": tmp,
                "T3_SETTINGS_SYNC_NO_LAUNCHCTL": "1",
                "XDG_CONFIG_HOME": f"{tmp}/xdg",
            }
            subprocess.run([sys.executable, "-I", str(HERE / "t3-settings-sync"), "install", "ace"], env=env, check=True, capture_output=True)
            plist = (Path(tmp) / f"{sync.LABEL}.plist").read_text()
            self.assertIn("<string>--apply</string>\n\t\t<string>ace</string>", plist)
            self.assertIn("WatchPaths", plist)
            self.assertIn("settings.json</string>", plist)
            self.assertIn("t3-pstack/models.md</string>", plist)
            self.assertIn("EnvironmentVariables", plist)
            self.assertIn(f"{tmp}/xdg</string>", plist)

    def test_probe_local_projects_reads_sqlite_and_git_checkout(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            userdata = tmp_path / "userdata"
            userdata.mkdir()
            repo = tmp_path / "Molt"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/Artic0din/Molt.git"], check=True)
            con = sqlite3.connect(str(userdata / "statev2.sqlite"))
            con.execute("CREATE TABLE projection_projects (project_id TEXT, workspace_root TEXT, deleted_at TEXT)")
            con.execute("INSERT INTO projection_projects VALUES ('p-molt', ?, NULL)", (str(repo),))
            con.commit()
            con.close()
            with patch.object(sync, "USERDATA", userdata):
                self.assertEqual(sync.probe_local_projects(), {"github.com/artic0din/molt": "p-molt"})


if __name__ == "__main__":
    unittest.main()
