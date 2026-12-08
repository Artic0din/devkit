"""Exercise the fleet command with two isolated, synthetic host processes."""
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

CLI = Path(__file__).with_name("fleet-verify")


class FleetVerifier(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.policy = {"hosts": {"local": "first", "second": "second"}, "workspace": "~/example",
                       "providers": {"agent": {"versionCommand": ["agent", "--version"],
                       "catalogCommand": ["agent", "list"], "version": "v1", "required": ["nested"],
                       "removed": ["retired"], "composerSkill": "nested", "composerDisplay": "group:nested"}}}
        sample = {"workspace": "/home/fixture/example", "cli": {"agent": "v1"}, "native": {"agent": ["nested"]},
                  "composer": {"agent": {"cold": True, "selected": "nested", "inserted": "nested",
                                         "provider": "agent", "workspace": "/home/fixture/example",
                                         "selectedLabel": "/skill:group:nested", "insertedLabel": "group:nested"}},
                  "t3": {"enabled": ["agent"], "catalogs": {"agent": {"status": "ready",
                        "auth": "authenticated", "version": "v1", "workspace": True,
                        "skills": ["nested"], "commands": [], "signatures": ["group/nested"]}}}}
        self.data = {host: copy.deepcopy(sample) for host in self.policy["hosts"]}
        for host, name in self.policy["hosts"].items():
            self.data[host]["hostname"] = self.data[host]["t3"]["hostname"] = name
        for program, host in [("bun", "local"), ("ssh", "second")]:
            exe = self.root / program
            exe.write_text(f'#!/bin/sh\ncat >/dev/null\ncat "$FIXTURE/{host}.json"\n')
            exe.chmod(0o755)

    def run_cli(self) -> subprocess.CompletedProcess:
        for host, record in self.data.items():
            (self.root / (host + ".json")).write_text(json.dumps(record))
        policy = self.root / "policy.json"
        policy.write_text(json.dumps(self.policy))
        files = {p: p.read_bytes() for p in self.root.iterdir()}
        result = subprocess.run([CLI, policy], text=True, capture_output=True,
                                env={**os.environ, "FIXTURE": str(self.root),
                                     "PATH": str(self.root) + ":" + os.environ["PATH"]})
        self.assertEqual(files, {p: p.read_bytes() for p in self.root.iterdir()})
        return result

    def test_missing_provider_on_every_host_then_repair(self) -> None:
        for record in self.data.values():
            record["t3"]["enabled"] = ["other"]
        for _ in range(2):
            run = self.run_cli()
            self.assertEqual(run.returncode, 1)
            self.assertIn("missing enabled provider", run.stdout)
        for record in self.data.values():
            record["t3"]["enabled"] = ["agent"]
        self.assertEqual(self.run_cli().stdout.strip(), "MATCH")

    def test_command_only_retired_native_and_absent_host(self) -> None:
        bad = self.data["second"]
        entry = bad["t3"]["catalogs"]["agent"]
        entry.update(skills=[], commands=["nested", "retired"])
        bad["native"]["agent"].append("retired")
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        for text in ["command only", "T3 removed entry present", "native removed entry present"]:
            self.assertIn(text, result.stdout)
        self.data["second"] = {}
        self.assertIn("UNVERIFIED second host identity", self.run_cli().stdout)

    def test_malformed_nested_data(self) -> None:
        self.data["second"]["t3"] = ["invalid"]
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)

    def test_qualified_labels_and_equivalent_workspace(self) -> None:
        self.policy["workspace"] += "/"
        self.assertEqual(self.run_cli().returncode, 0)
        agent = self.data["second"]["composer"]["agent"]
        agent.update(selectedLabel="/skill:wrong:nested", insertedLabel="wrong:nested")
        self.data["second"]["t3"]["catalogs"]["agent"]["labels"] = ["package:retired"]
        self.policy["providers"]["agent"]["removed"].append("package:retired")
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("cold composer", result.stdout)
        self.assertIn("removed entry present: package:retired", result.stdout)

    def test_composer_must_match_the_resolved_host_workspace(self) -> None:
        self.policy["workspace"] = "/home/fixture/alias/.."
        self.data["second"]["composer"]["agent"]["workspace"] = "/home/fixture"
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("UNVERIFIED second agent cold composer", result.stdout)

    def test_composer_rejects_parent_segment_in_observed_workspace(self) -> None:
        self.data["second"]["composer"]["agent"]["workspace"] = "/home/fixture/example/../example"
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("UNVERIFIED second agent cold composer", result.stdout)

    def test_server_without_optional_hostname_requires_expected_environment(self) -> None:
        server = self.data["second"]["t3"]
        del server["hostname"]
        server["environmentId"] = "environment-b"
        self.assertEqual(self.run_cli().returncode, 1)
        self.policy["environmentIds"] = {"second": "environment-b"}
        self.assertEqual(self.run_cli().returncode, 0)
        self.policy["environmentIds"]["second"] = "environment-a"
        self.assertEqual(self.run_cli().returncode, 1)

    def test_real_selection_and_full_membership_required(self) -> None:
        bad = self.data["second"]
        bad["composer"]["agent"].update(inserted="/nested", provider="other")
        bad["native"]["agent"].append("hidden")
        bad["cli"]["agent"] = "v2"
        bad["t3"]["catalogs"]["agent"]["signatures"] = ["different/nested"]
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        for text in ["cold composer", "native skills absent from T3", "T3 skill identities", "CLI expected"]:
            self.assertIn(text, result.stdout)
        del self.policy["providers"]["agent"]["composerSkill"]
        self.assertEqual(self.run_cli().returncode, 2)


class FourHostCrossOsFleetVerifier(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.hosts = {"local": "Max", "rex": "Rex", "ace": "Ace", "docker-box": "docker-box"}
        self.policy = {
            "hosts": self.hosts,
            "workspace": "~/Metisary/Enviroment/config",
            "checkHygiene": True,
            "configRepo": {
                "path": "~/Metisary/Enviroment/config",
                "remote": "origin",
                "branch": "main",
                "requireOriginMain": True,
            },
            "providers": {
                "claudeAgent": {
                    "versionCommand": ["claude", "--version"],
                    "catalogCommand": ["fleet-native-catalog", "claude"],
                    "version": "2.1.337 (Claude Code)",
                    "required": ["babysit-pr"],
                    "macosOnly": ["xctrace"],
                    "removed": ["chief-of-staff"],
                    "composerSkill": "babysit-pr",
                    "composerDisplay": "babysit-pr",
                    "composerHosts": ["local", "rex", "ace"],
                },
                "acpRegistry_devin": {
                    "versionCommand": ["devin", "--version"],
                    "version": "devin 3000.16",
                    "workspaceSkillsSupported": False,
                    "allowUnauthenticatedHosts": {"docker-box": "Devin login blocked on headless Linux"},
                },
            },
        }
        self.data = {}
        for host, name in self.hosts.items():
            is_linux = host == "docker-box"
            ws = "/home/ryan/Metisary/Enviroment/config" if is_linux else "/Users/ryanfoyle/Metisary/Enviroment/config"
            skills = ["babysit-pr"] if is_linux else ["babysit-pr", "xctrace"]
            sigs = [json.dumps([s, s, "user", True, False]) for s in skills]
            self.data[host] = {
                "platform": "linux" if is_linux else "darwin",
                "home": "/home/ryan" if is_linux else "/Users/ryanfoyle",
                "hostname": name,
                "workspace": ws,
                "hygiene": {"brokenSymlinks": [], "wrongOsHomePaths": [], "skillAttributionViolations": []},
                "configRepo": {"head": "abc1234", "branch": "main", "dirty": False, "originHead": "abc1234"},
                "cli": {
                    "claudeAgent": "2.1.337 (Claude Code)",
                    "acpRegistry_devin": None if is_linux else "devin 3000.16",
                },
                "native": {"claudeAgent": list(skills)},
                "composer": {} if is_linux else {
                    "claudeAgent": {
                        "cold": True,
                        "selected": "babysit-pr",
                        "inserted": "babysit-pr",
                        "provider": "claudeAgent",
                        "workspace": ws,
                        "selectedLabel": "/skill:babysit-pr",
                        "insertedLabel": "babysit-pr",
                    }
                },
                "t3": {
                    "hostname": name,
                    "enabled": ["acpRegistry_devin", "claudeAgent"],
                    "catalogs": {
                        "claudeAgent": {
                            "status": "ready",
                            "auth": "authenticated",
                            "version": "2.1.337",
                            "workspace": True,
                            "skills": list(skills),
                            "commands": list(skills),
                            "signatures": sigs,
                        },
                        "acpRegistry_devin": {
                            "status": "ready",
                            "auth": "unknown" if is_linux else "authenticated",
                            "version": "3000.16",
                            "workspace": False,
                            "skills": [],
                            "commands": [],
                            "signatures": [],
                        },
                    },
                },
            }

        bun_stub = self.root / "bun"
        bun_stub.write_text('#!/bin/sh\ncat >/dev/null\ncat "$FIXTURE/local.json"\n')
        bun_stub.chmod(0o755)
        ssh_stub = self.root / "ssh"
        ssh_stub.write_text(
            '#!/bin/sh\n'
            'cat >/dev/null\n'
            'for arg in "$@"; do\n'
            '  if [ -f "$FIXTURE/$arg.json" ]; then cat "$FIXTURE/$arg.json"; exit 0; fi\n'
            'done\n'
            'exit 1\n'
        )
        ssh_stub.chmod(0o755)

    def run_cli(self) -> subprocess.CompletedProcess:
        for host, record in self.data.items():
            (self.root / f"{host}.json").write_text(json.dumps(record))
        policy = self.root / "policy.json"
        policy.write_text(json.dumps(self.policy))
        return subprocess.run(
            [CLI, policy],
            text=True,
            capture_output=True,
            env={**os.environ, "FIXTURE": str(self.root), "PATH": str(self.root) + ":" + os.environ["PATH"]},
        )

    def test_four_host_match_with_macos_only_and_blocked_login(self) -> None:
        res = self.run_cli()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("BLOCKED docker-box acpRegistry_devin: Devin login blocked on headless Linux", res.stdout)
        self.assertTrue(res.stdout.strip().endswith("MATCH"))

    def test_broken_symlink_and_wrong_os_path_fail(self) -> None:
        self.data["docker-box"]["hygiene"]["brokenSymlinks"] = [".claude/skills/dead -> ../../.agents/skills/dead"]
        self.data["docker-box"]["hygiene"]["wrongOsHomePaths"] = [".claude/CLAUDE.md -> /Users/ryanfoyle/Metisary/Enviroment/config/AGENTS.MD"]
        self.data["rex"]["hygiene"]["wrongOsHomePaths"] = [".claude/CLAUDE.md -> /home/ryan/Metisary/Enviroment/config/AGENTS.MD"]
        res = self.run_cli()
        self.assertEqual(res.returncode, 1)
        self.assertIn("broken symlinks", res.stdout)
        self.assertIn("docker-box wrong-OS home paths", res.stdout)
        self.assertIn("rex wrong-OS home paths", res.stdout)

    def test_macos_only_leaked_on_linux_or_missing_on_darwin_fails(self) -> None:
        self.data["docker-box"]["native"]["claudeAgent"].append("xctrace")
        self.data["docker-box"]["t3"]["catalogs"]["claudeAgent"]["skills"].append("xctrace")
        self.data["ace"]["native"]["claudeAgent"].remove("xctrace")
        self.data["ace"]["t3"]["catalogs"]["claudeAgent"]["skills"].remove("xctrace")
        res = self.run_cli()
        self.assertEqual(res.returncode, 1)
        self.assertIn("docker-box claudeAgent native removed entry present: xctrace", res.stdout)
        self.assertIn("ace claudeAgent native xctrace: missing", res.stdout)

    def test_config_repo_mismatch_and_dirty_checkout_fail(self) -> None:
        self.data["rex"]["configRepo"]["head"] = "old0000"
        self.data["ace"]["configRepo"]["dirty"] = True
        self.data["docker-box"]["configRepo"]["branch"] = "feat/other"
        res = self.run_cli()
        self.assertEqual(res.returncode, 1)
        self.assertIn("configRepo HEAD", res.stdout)
        self.assertIn("ace configRepo dirty checkout", res.stdout)
        self.assertIn("docker-box configRepo branch expected 'main', observed 'feat/other'", res.stdout)

    def test_failed_provider_refresh_not_masked_as_blocked_login(self) -> None:
        self.data["docker-box"]["t3"]["catalogs"]["acpRegistry_devin"] = None
        res = self.run_cli()
        self.assertEqual(res.returncode, 1)
        self.assertNotIn("BLOCKED docker-box acpRegistry_devin", res.stdout)
        self.assertIn("UNVERIFIED docker-box acpRegistry_devin T3 ready and authenticated", res.stdout)

    def test_missing_platform_fails_when_macos_only_configured(self) -> None:
        del self.data["docker-box"]["platform"]
        res = self.run_cli()
        self.assertEqual(res.returncode, 1)
        self.assertIn("platform for macosOnly skills", res.stdout)

    def test_skill_attribution_violation_fails(self) -> None:
        self.data["docker-box"]["hygiene"]["skillAttributionViolations"] = ["bad-skill/SKILL.md"]
        res = self.run_cli()
        self.assertEqual(res.returncode, 1)
        self.assertIn("docker-box skill attribution violations: ['bad-skill/SKILL.md']", res.stdout)

    def test_missing_skill_attribution_key_marks_unverified(self) -> None:
        del self.data["docker-box"]["hygiene"]["skillAttributionViolations"]
        res = self.run_cli()
        self.assertEqual(res.returncode, 1)
        self.assertIn("UNVERIFIED docker-box filesystem hygiene", res.stdout)


if __name__ == "__main__":
    unittest.main()
