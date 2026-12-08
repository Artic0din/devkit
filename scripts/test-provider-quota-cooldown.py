#!/usr/bin/env python3
"""Offline tests for scripts/provider-quota-cooldown."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("provider-quota-cooldown")


class ProviderQuotaCooldownTest(unittest.TestCase):
    def run_cli(
        self, *args: str, state_file: Path, now: str = "2026-12-08T00:00:00Z"
    ) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "PROVIDER_QUOTA_COOLDOWN_FILE": str(state_file),
            "PROVIDER_QUOTA_COOLDOWN_NOW": now,
        }
        return subprocess.run(
            ["python3", str(SCRIPT), *args],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_set_check_list_expire_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "cfg" / "quota-cooldown.json"

            # Unrecorded provider is available
            c0 = self.run_cli("check", "codex", state_file=state)
            self.assertEqual(c0.returncode, 0, c0.stderr)

            # Offset-free timestamp is rejected cleanly
            bad_ts = self.run_cli("set", "codex", "--until", "2026-04-05T02:30:00", state_file=state)
            self.assertEqual(bad_ts.returncode, 2)
            self.assertIn("explicit timezone offset", bad_ts.stderr)

            # Set cooldown and verify 0600 file / 0700 created dir permissions
            s1 = self.run_cli(
                "set",
                "codex",
                "--until",
                "2026-12-10T07:29:00Z",
                "--reason",
                "weekly cap",
                state_file=state,
            )
            self.assertEqual(s1.returncode, 0, s1.stderr)
            self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(state.parent.stat().st_mode), 0o700)

            # Active cooldown returns exit 1
            c1 = self.run_cli("check", "codex", state_file=state, now="2026-12-08T12:00:00Z")
            self.assertEqual(c1.returncode, 1)
            self.assertIn("weekly cap", c1.stdout)

            # JSON list reports active=True
            l1 = self.run_cli("list", "--json", state_file=state, now="2026-12-08T12:00:00Z")
            self.assertEqual(l1.returncode, 0, l1.stderr)
            parsed = json.loads(l1.stdout)
            self.assertEqual(parsed["providers"][0]["provider"], "codex")
            self.assertTrue(parsed["providers"][0]["active"])

            # After reset timestamp, provider is available again
            c2 = self.run_cli("check", "codex", state_file=state, now="2026-12-10T08:00:00Z")
            self.assertEqual(c2.returncode, 0)
            self.assertIn("expired", c2.stdout)

            # Clear removes the entry
            cl = self.run_cli("clear", "codex", state_file=state)
            self.assertEqual(cl.returncode, 0)
            l2 = self.run_cli("list", "--json", state_file=state)
            self.assertEqual(json.loads(l2.stdout)["providers"], [])

    def test_existing_parent_dir_mode_preserved_and_concurrent_writes_atomic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            existing_dir = Path(tmp) / "shared"
            existing_dir.mkdir(mode=0o755)
            os.chmod(existing_dir, 0o755)
            state = existing_dir / "quota-cooldown.json"

            def writer(idx: int) -> int:
                res = self.run_cli(
                    "set",
                    f"prov-{idx}",
                    "--until",
                    "2026-12-10T07:29:00Z",
                    state_file=state,
                )
                return res.returncode

            with ThreadPoolExecutor(max_workers=8) as pool:
                codes = list(pool.map(writer, range(16)))
            self.assertEqual(codes, [0] * 16)
            self.assertEqual(stat.S_IMODE(existing_dir.stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o600)
            listing = json.loads(self.run_cli("list", "--json", state_file=state).stdout)
            self.assertEqual(len(listing["providers"]), 16)


if __name__ == "__main__":
    unittest.main()
