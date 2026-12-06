---
summary: What each DevKit helper script does, plus the fleet decisions board and provider cleanup checks.
read_when:
  - Running, changing or scheduling a DevKit helper script.
  - Cleaning up a provider's skills or plugins on a fleet host.
  - Recording a fleet setup decision.
---
# Helpers

## Scripts

- `scripts/agent-sweep`: reports agent worktrees, branches, idle `node_modules` and unavailable simulators in the shared worktree folder, `~/Metisary/Projects`, `~/Development`, `/private/tmp` and older agent worktree folders (Cursor, Codex, T3, Conductor, Orca, Emdash). `--apply` removes finished worktrees at any age (clean, and their tip is a merged PR's head or their remote branch was deleted after merging) and every worktree idle for `--days` (default 10, counting both Git activity and T3 Code thread or snooze timestamps in `statev2.sqlite`), each with its branch, uncommitted and unmerged work included, plus merged branches, scratch entries idle as long, `agent-job` folders whose job ended without cleanup (with the Colima profile and disk they recorded), and unavailable simulators. It keeps locked worktrees, ones a process works in, and ones holding nested repositories, submodules, or ignored files that are not rebuildable folders or junk such as `.DS_Store`, since those could be secrets. Tested by `scripts/test-agent-sweep.py`.
- `scripts/agent-job`: `run [--colima] -- COMMAND` runs one agent job in its own scratch folder, `~/Metisary/Enviroment/scratch/agent-job/<id>/`, and with `--colima` its own Colima profile `agent-job-<id>`, without switching the Docker context. When the command succeeds, fails or is interrupted, it deletes that profile with its data disk, checks nothing is left, and removes the folder. A job killed before cleanup is finished by the nightly sweep once neither the job nor its command still runs; the `default` profile and any profile a job did not record are never touched, and a folder holding a Git checkout is kept. Tested by `scripts/test-agent-job.py`.
- `scripts/agent-bin/xcodebuild`: a shim that gives agent builds without `-derivedDataPath` a DerivedData folder (Swift package clones included) outside Git worktrees: the job folder inside `agent-job run`, else `~/Metisary/Enviroment/scratch/xcode/<worktree>-<hash>/`, which the sweep removes once idle for 10 days. Target-based and default builds use scratch for products, intermediates and package clones. Explicit DerivedData and cloned-package paths outside the current and selected project or workspace worktrees are supported. For paths inside the worktree, the shim reports the scratch path to use for both the build and subsequent commands.
- `scripts/agent-sweep-schedule`: `install` adds a LaunchAgent that runs the sweep daily at 03:30 with `--apply`, writing `~/Library/Logs/agent-sweep/YYYY-MM-DD.tsv` and `latest.tsv` and keeping 14 reports; `status`, `run` and `uninstall` do what they say. Run `agent-sweep` without `--apply` for a report that removes nothing.
- `scripts/t3-settings-sync` keeps every T3 Code setting the same on `max`, `rex` and `ace`, whichever Mac it runs on. Any Mac can change a setting and the most recent change wins, per setting: each top-level key in `settings.json` and `client-settings.json`, plus `keybindings.json` and `~/.config/t3-pstack/models.md` as whole files. Nothing is excluded, so providers, paths, microphones and load-balancing weights sync too, and a removed setting is removed everywhere. Project script and settings overrides sync per repository when it has a unique Git remote canonical key on both Macs; other project overrides stay where they are and the report lists them. Each Mac records the last value and time of every setting in `~/Library/Application Support/t3-settings-sync/state.json`, which is how it tells its own edits from values sync wrote. Without `--apply` it prints one line per Mac per setting it would change and which Mac it comes from. `--apply` writes the changes, skips a file that changed during the run until the next run, and keeps one `.bak-fleet-sync` per file. A Mac it cannot reach is skipped and the run exits 1. Pass host names to choose the peers instead of the other two fleet Macs. It also reports `server-runtime.json` version skew. `install` loads a LaunchAgent that applies on watched file changes and every 15 minutes. `status` shows whether the job is loaded and where it last ran. `uninstall` removes it. Restart T3 Code to pick up desktop-only settings.
- `scripts/t3-workflows`: `install`, `status`, and `uninstall` manage symlinks from `~/.t3/workflows/` (or `$T3CODE_WORKFLOWS`) to DevKit's config-driven T3 Code workflows under `workflows/t3/`, leaving non-DevKit workflows and local `~/.t3/workflows/.config/*.json` files untouched. Tested by `scripts/test-t3-workflows.py`. See [T3 Code workflows](t3-workflows.md).
- `scripts/agent-locations`: `install` puts every agent's worktrees in `~/Metisary/Enviroment/worktrees/<tool>/` and temp files in `~/Metisary/Enviroment/scratch/<tool>/`. Claude Code gets `CLAUDE_CODE_TMPDIR`, the `hooks/claude-worktree.py` WorktreeCreate and WorktreeRemove hooks (removal keeps a worktree with uncommitted, untracked or possibly secret ignored files), and a `hooks/claude-session-env.sh` SessionStart hook that puts `scripts/agent-bin` first on its commands' `PATH`; Claude Code gets the `hooks/t3-fleet-host.py` PreToolUse hook, which blocks `delegate_task` and `t3_thread_launch` calls that name no `environmentId`; Cursor's and Codex's worktree folders and T3's scratch folder, which have no setting, become links into the shared folders. `status` reports drift. Scratch idle for 10 days is swept even if a long-idle Claude session still owns it. Tested by `scripts/test-agent-locations`, `hooks/test-claude-worktree.py` and `hooks/test-t3-fleet-host.py`.
- `scripts/gh-upload`: `-R OWNER/REPO FILE...` uploads images or videos to GitHub's user-attachments CDN with the `gh` token and prints one embeddable line per file. Tested by `scripts/test-gh-upload.py`.
- `scripts/docs-list.ts`: walks `docs/`, enforces `summary` and `read_when` front matter, prints onboarding summaries.
- `scripts/release-version.py`: `next` picks DevKit's next `vX.Y.Z` release from the Conventional Commits since the latest published release, or no release. Tested by `scripts/test-release-version.py`.
- `scripts/generate-changelog.py`: `release` writes the GitHub Release body from each merged pull request's `## Release Notes`, `update` inserts the technical record into `CHANGELOG.md`, and `check-pr` enforces the `## Release Notes` contract in CI. Tested by `scripts/test-generate-changelog.py`. See [Releasing](RELEASING.md).
- `scripts/browser-tools.ts`: standalone Chrome DevTools helper (`start --profile`, `nav`, `eval`, `screenshot`, `console`, `network`, `search --content`, `content`, `inspect`, `kill --all --force`); build a binary with `bun build scripts/browser-tools.ts --compile --target bun --outfile bin/browser-tools`.

[Fleet verification](fleet-verification.md) compares active native and T3 catalogs, command-line versions and a fresh composer selection across hosts.

## Provider cleanup

Before an authorized provider cleanup, verify the requested recovery choice on that host.
For a requested backup, pass the pre-change archive, every active registration file (including enabled plugins and marketplaces), and the installed payload paths relative to the archive root.
Include explicit tar entries for every parent directory beneath the supplied root and preserve their permission bits.
The preflight checks each directory and file in a requested payload subtree, including empty directories.
For example, `scripts/provider-cleanup-check preflight --archive BACKUP.tar.gz --root SOURCE --registration plugins.json --registration marketplaces.json --payload skills` checks the live bytes against the archive without extracting it.
Use `preflight --no-backup` only when that cleanup explicitly authorizes proceeding without a backup.
After cleaning the first host, run `scripts/provider-cleanup-check pilot --startup '["devin","skills","list","--json"]' --catalog '["devin","skills","list","--json"]' --expect RETAINED_SKILL` with that provider's native commands and an expected usable skill.
Run the next host's cleanup only after both checks succeed.
When a deliberate full wipe leaves no skills, reinstall one intended skill on the pilot and demonstrate discovery before continuing.

## Fleet decisions

On a machine with the fleet manager installed separately, open its board with `open "$HOME/Metisary/Enviroment/manager/fleet/dashboard/Open dashboard.command"` and choose **Decisions**.
Use **Still to do** for work awaiting installation or verification.
When a setup decision changes, mark the old decision **Changed later** and record its replacement, reason, source, and affected machines in the board.
For a skill, include its upstream source and which provider installs it.
For a removal, keep an open item for each affected host or application until its absence has been checked there.
Keep account identifiers, credentials and private machine inventories in their existing local stores.
