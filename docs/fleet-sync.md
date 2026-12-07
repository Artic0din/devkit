---
summary: Declarative, cross-OS, scheduled sync for skills, relative provider links, core plugins, AGENTS.MD, T3 workflows, and DevKit config fast-forward.
read_when:
  - Converging skills, plugins, instruction symlinks, or workflows across macOS and Linux fleet hosts.
  - Installing or troubleshooting the scheduled fleet-sync LaunchAgent or systemd user timer.
---
# Declarative cross-OS fleet sync

Run `scripts/fleet-sync` to preview drift (dry-run by default), `scripts/fleet-sync --apply` to converge, and `scripts/fleet-sync install` from the main `~/Metisary/Enviroment/config` checkout to schedule periodic convergence.

## What it manages

Declared in `config/fleet-manifest.json` (with an optional private machine-local overlay at `~/.config/devkit/fleet-manifest.local.json`, never committed to this public repository):

1. `~/Metisary/Enviroment/config` fast-forward via `git pull --ff-only origin main`. Dirty tracked checkouts and non-`main` branches are skipped with a warning. Sibling folders under `~/Metisary/Enviroment` are never touched.
2. `~/.agents/skills` and `~/.agents/.skill-lock.json`, reconciled by SHA-256 tree digest from the canonical source host. `macosOnly` skills are installed on `darwin` and kept absent on `linux`.
3. Core plugins across Claude Code (`claude plugin marketplace add` / `install` / `enable`), Codex (`~/.codex/plugins/cache` and `~/.codex/config.toml`), and Antigravity (`~/.gemini/config/plugins`, T3 Antigravity relative plugin links, and the `superpowers` SessionStart hook).
4. Relative provider skill symlinks (`~/.claude/skills`, `~/.gemini/config/skills`, `~/.t3/userdata/providers/antigravity/*/config/skills`, `~/.copilot/skills`, `~/.devin/skills`, and relativized `~/.cursor/skills`) with provider-owned folders such as `~/.claude/skills/synced` preserved untouched.
5. Relative `AGENTS.MD` instruction symlinks (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.gemini/GEMINI.md`, `~/.copilot/copilot-instructions.md`, and T3 Antigravity `GEMINI.md`).
6. Relative T3 workflow symlinks from `~/Metisary/Enviroment/config/workflows/t3/*.ts` into `~/.t3/workflows/`.

## Safety invariants

- **Dry-run default:** Running `scripts/fleet-sync` without `--apply` writes nothing (including `.git/index`, via `--no-optional-locks`).
- **Pre-change verified backups:** Before deleting or replacing any real skill or plugin directory, `scripts/fleet-sync --apply` creates a tar.gz archive under `~/Metisary/Enviroment/backups/` and verifies it with `scripts/provider-cleanup-check preflight`. A preflight failure aborts before any deletion.
- **Strict idempotency:** A second `--apply` run performs 0 writes, creates 0 backups, and emits 0 diff lines.
- **Cross-OS scheduling:** `scripts/fleet-sync install` writes `com.metisary.fleet-sync` (`~/Library/LaunchAgents/`) on macOS and `fleet-sync.service` + `fleet-sync.timer` (`~/.config/systemd/user/`) on Linux, refusing to install from a git worktree.
