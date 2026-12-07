---
summary: 'Config-driven T3 Code durable workflows hosted in DevKit and linked into ~/.t3/workflows/.'
read_when:
  - Installing, configuring, or updating DevKit T3 Code workflows.
  - Adding a new portable T3 Code workflow under workflows/t3/.
---
# T3 Code workflows

DevKit stores reusable T3 Code durable workflows under `workflows/t3/*.ts`.
Machine-specific paths, endpoints, container names, and macOS Keychain lookup identifiers stay outside this repository in `~/.t3/workflows/.config/<workflow>.json` (dotfolders are ignored by T3 Code's workflow loader).

## Install and status

Turn on **Settings → Labs → Workflows** in T3 Code, then link the DevKit workflows:

```sh
scripts/t3-workflows install
scripts/t3-workflows status
```

- `scripts/t3-workflows install` symlinks every `workflows/t3/*.ts` file into `~/.t3/workflows/` (or `$T3CODE_WORKFLOWS`) and creates `~/.t3/workflows/.config/` with mode `0700`.
- Existing user-owned workflows in `~/.t3/workflows/` are left untouched.
  Use `--force` to back up a conflicting file to `*.bak-devkit` before replacing it with a symlink.
- `scripts/t3-workflows uninstall` removes only symlinks pointing into DevKit and keeps `.config/` and user workflows intact.

Scheduled triggers skip cleanly when their `.config/<workflow>.json` file is absent or configured repositories are not present on that machine.
All workflows run with `skipApproval` defaulting to `true` so unattended schedules do not stall on silent approval prompts; pass `{"skipApproval": false}` manually to require interactive approval.

## Included workflows

### `dockhand-git-deploy.ts`

Polls a Git remote branch every 15 minutes (`dockhand-git-deploy-poll`) and deploys verified commits to a container managed by Dockhand (`dockhand-git-deploy`):

1. Compares both the remote stamp file (`.deployed-sha`) and full Git blob SHA-1 hashes against the remote branch tip.
2. Revalidates the target commit inside a per-container lock, waits durably until `/proc/<pid>/comm` and optional daemon job endpoints are idle, uploads changed files atomically in compressed batches, and verifies every file blob.
3. Restarts the target container idempotently through the Dockhand container (`docker stop` / `docker start`), checks startup logs for zero tracebacks (and an optional `loadedLogPattern`), runs optional live health/service probes, and stamps `.deployed-sha` only after live verification passes.

Every tracked entry in the target commit must be a regular `100644` file.
An executable, symlink, or submodule anywhere in the tree aborts the deploy before any file is written.

The idle check treats every process except PID 1 as active work, so the target's application must run as PID 1 (no separate init or supervisor process).

Example `~/.t3/workflows/.config/dockhand-git-deploy.json`:

```json
{
  "label": "My Services",
  "repoPath": "~/Projects/example-services",
  "remote": "origin",
  "branch": "main",
  "dockhandBaseUrl": "http://nas.example.local:3001",
  "dockhandEnvId": "1",
  "keychainService": "example-dockhand-token",
  "keychainAccount": "example-user",
  "targetContainer": "example-app",
  "dockhandContainer": "dockhand",
  "remoteTargetDir": "/app/services",
  "remotePython": "/opt/venv/bin/python",
  "stampFile": ".deployed-sha",
  "loadedLogPattern": "Loaded\\s+\\d+\\s+services[^\\n]*",
  "apiProbe": {
    "configYamlPath": "/config/app/config.yaml",
    "secretYamlPath": ["serve", "api_secret"],
    "secretHeader": "X-Secret-Key",
    "healthUrl": "http://127.0.0.1:8786/api/health",
    "jobsUrl": "http://127.0.0.1:8786/api/download/jobs",
    "dashboardKeyYamlPath": ["serve", "dashboard", "key"],
    "dashboardStatusUrl": "http://127.0.0.1:8786/api/dashboard/status",
    "servicesUrl": "http://127.0.0.1:8786/api/services",
    "serviceImport": {
      "module": "app.core.services",
      "className": "Services",
      "loadMethod": "load",
      "expectedPathTemplate": "/app/services/{tag}/__init__.py",
      "fallbackTag": "DEFAULT"
    }
  }
}
```

The `apiProbe` block and `loadedLogPattern` are optional.
Omit `apiProbe` for containers without an authenticated internal HTTP API.
On Linux hosts without macOS Keychain, pass `tokenFile` (a regular non-symlink file with mode `0600` or `0400` holding the bearer token) or `tokenEnv` instead of `keychainService` and `keychainAccount`.

### `silo-contract-sync.ts`

Checks `Silo-Server/silo-server` contract drift daily at `09:00` local time (`silo-contract-sync-daily`) and launches parallel worktree agents (`silo-contract-sync`) for `Auger-tvOS` and `Auger-Tizen`:

1. Compares consumed vendored files by exact Git blob SHA-1 from `origin/main` in each client (`SELECTED`/`AUTHORED` fixtures, filtered `index.json`, `fixtures.schema.json`, `DiagnosticsContract`, and `SettingsContract` for tvOS; `SELECTED`/`KEPT` fixtures, Settings manifest SHA-256, and `playback-v3` schemas for Tizen).
2. Runs isolated worktree agents that execute each client's `scripts/sync-apiv2-fixtures.sh` + tests and open ready-for-review pull requests when tests pass.
3. Advances per-client cursors (`silo-contract-sync/handled-sha/tvos` and `.../tizen`) only on `pr_opened`, `no_changes`, or explicit skip so blocked or failed runs are retried automatically.

Example `~/.t3/workflows/.config/silo-contract-sync.json`:

```json
{
  "siloServerRepo": "~/Projects/silo-server",
  "siloServerRemote": "upstream",
  "siloServerBranch": "main",
  "augerTvosRepo": "~/Projects/silo-apple",
  "augerTizenRepo": "~/Projects/silo-tizen",
  "tvosEnvironmentId": "<optional linked macOS T3 environment id>",
  "tvosProject": "<destination T3 project id or absolute path>",
  "tvosServerRepo": "/path/on/target/host/silo-server"
}
```

When orchestrated from a Linux host, set `tvosEnvironmentId` plus `tvosProject` (a destination T3 project ID or absolute path — never a tilde path) and `tvosServerRepo` (destination-host absolute path, and matching `tizen*` overrides when needed) so the daily drift check runs locally with zero LLM tokens and dispatches Xcode builds to a linked Mac.

### `ready-for-agent-worker.ts`

Picks up GitHub issues labelled `ready-for-agent` and carries each one through to a merged pull request without a human in the loop, unless a brake trips:

- `ready-for-agent-scanner` runs every 15 minutes and starts one `ready-for-agent-worker` run per new issue, within each repository's `dailyCap`.
  With `drainBacklog: false`, only issues labelled after the repository was first scanned are picked up.
- Each worker checks the issue was written or labelled by `ownerLogin`, claims one free reachable host from `hosts`, and has an agent implement the fix in a fresh worktree on that host and run the repository's `localChecks`.
- An agent from a second model family reviews the change before the PR opens and again on every new head commit.
- The worker waits for CI, gives review bots five minutes to report, and squash-merges with the head commit pinned.
- It merges only when every job in `requiredCiChecks` succeeded as a GitHub Actions job on that commit.
  Checks from other apps and legacy commit statuses never count toward `requiredCiChecks`.
- When GitHub Actions billing stopped a job before it got a runner, the worker runs the local equivalents instead, following the quota fallback in [agent-operations.md](agent-operations.md#github-actions-quota-fallback).
- Failing checks and unresolved review threads go back to the implementing agent, for up to three fix rounds.
- Human comments or reviews, changes to workflow files or `CODEOWNERS`, large diffs and missing required jobs stop the run and ask what to do instead of merging.

Example `~/.t3/workflows/.config/ready-for-agent-worker.json`:

```json
{
  "ownerLogin": "example-owner",
  "hosts": [
    { "key": "build-mac", "label": "Build Mac", "environmentId": "<T3 environment id>", "sshAlias": "build-mac" }
  ],
  "repos": [
    {
      "repo": "example-owner/example-app",
      "shortName": "example-app",
      "localPath": "~/Projects/example-app",
      "baseBranch": "main",
      "isFork": false,
      "expectsCiChecks": true,
      "requiredCiChecks": ["Lint", "Unit tests"],
      "drainBacklog": false,
      "dailyCap": 2,
      "preferredHost": null,
      "requiredTools": ["gh", "node"],
      "githubDeletesBranchOnMerge": true,
      "repoGuidance": ["Read AGENTS.md before changing anything."],
      "localChecks": ["npm test"]
    }
  ]
}
```

`localPath` must exist at the same path on the T3 server machine and on every host; the worker checks it over SSH on the claimed host before implementing.
Each run reads this file once, so later edits apply to new runs only.
Host `environmentId`s and repository slugs must be unique, and `localPath` must be absolute or start with `~/` and must not contain quotes, backslashes, `$` or backticks.
To run one issue by hand, start `ready-for-agent-worker` with `{"repo": "owner/name", "issueNumber": 123, "manual": true}`; `manual` lets it run without the `ready-for-agent` label, and `"skipTrustGate": true` also skips the check that `ownerLogin` wrote or labelled the issue.
`requiredCiChecks` lists GitHub Actions job names as they appear on a pull request's checks.
Leave out jobs that do not run on worker branches, such as push-only workflows filtered to branch names without `/`.

### `morning-pr-ci-sweep.ts`

Deterministic daily pull request and CI sweep (`morning-pr-ci-sweep-daily` at `07:30`, `morning-pr-ci-sweep` manual) replacing scheduled LLM prompt sweeps:

1. Paginates GitHub GraphQL search, nested `reviewThreads`, and `statusCheckRollup` contexts across every configured owner (`owners`), surfacing explicit coverage warnings if any search or nested list truncates.
2. Pins security-check failures (`Secret scan`, `CodeQL`, `gitleaks`) at P0, verifies GitHub Actions billing halts individually per job (confirming both `runner_id == null/0` with zero executed steps and the scheduler's billing diagnostic so real CI failures are never hidden), separates trusted authors from untrusted third-party PRs, and filters configured advisory/ignored checks.
3. Compares the canonical fingerprint against `T3.store` (inside durable steps) and skips with zero LLM tokens when nothing actionable changed; only escalates to `escalationModel` in `approval-required` / `plan` mode (configure `escalationProject` to a dedicated scratch/read-only project) when the user explicitly selects `investigate-top-failure`.

Example `~/.t3/workflows/.config/morning-pr-ci-sweep.json`:

```json
{
  "owners": ["example-owner", "example-org"],
  "ignoredCheckNames": ["Advisory Review Bot"],
  "ignoredRepoChecks": { "example-org/private-repo": ["hacs"] },
  "maxItemsPerGroup": 5
}
```

### `fleet-drift-issue-sweep.ts`

Deterministic daily fleet health and untriaged issue sweep (`fleet-drift-issue-sweep-daily` at `08:00`, `fleet-drift-issue-sweep` manual):

1. Scans open issues updated within `lookbackDays` across configured `owners` via paginated GraphQL, reporting untriaged issues and `ready-for-agent` counts per repository.
2. Probes each configured fleet host locally (`sshAlias: null`) or over `ssh -o BatchMode=yes`: free disk space, sudden disk drops against the previous `T3.store` baseline, `statev2.sqlite` size, dirty or off-`main` `~/Metisary/Enviroment/config`, `agent-sweep` blocked leftovers, `fleet-sync` scheduler status, and T3 Code service/CLI version parity.
3. Skips with zero LLM tokens when the fleet is healthy and nothing changed since the previous snapshot.

Example `~/.t3/workflows/.config/fleet-drift-issue-sweep.json`:

```json
{
  "owners": ["example-owner", "example-org"],
  "lookbackDays": 14,
  "hosts": [
    { "key": "linux-box", "label": "Linux Host", "sshAlias": null, "os": "linux", "diskFreeWarnGb": 20, "diskDropWarnGb": 20, "sqliteWarnMb": 2048 },
    { "key": "build-mac", "label": "Build Mac", "sshAlias": "build-mac", "os": "darwin", "diskFreeWarnGb": 20, "diskDropWarnGb": 20, "sqliteWarnMb": 2048 }
  ],
  "maxItemsPerGroup": 5
}
```

## Validation

Run `python3 scripts/test-t3-workflows.py` offline to test the installer, validate erasable TypeScript registration for every file in `workflows/t3/`, run the workflow unit tests in `scripts/test-ready-for-agent-worker.mjs` and `scripts/test-wave1-workflows.mjs`, and verify no private host paths, LAN IPs, or secret names appear in committed files.
