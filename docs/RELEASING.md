---
summary: 'How DevKit releases and writes CHANGELOG.md automatically, plus shared release guardrails for other repositories'
read_when:
  - Preparing a release or editing release notes.
  - Writing the Release Notes section of a DevKit pull request.
  - Changing .github/workflows/release.yml, scripts/release-version.py or scripts/generate-changelog.py.
---

# Releasing

DevKit releases itself.
Every user-facing change that lands on `main` becomes a GitHub Release titled `DevKit X.Y.Z`, and its technical record lands in `CHANGELOG.md`.
Do not edit `CHANGELOG.md` by hand in DevKit pull requests.

## Automatic releases

The **Release** workflow (`.github/workflows/release.yml`) runs after **CI** succeeds on a push to `main`.
`scripts/release-version.py` reads the Conventional Commit messages since the latest published release and picks the bump:

| Commits since the latest release | Bump |
| --- | --- |
| `feat!:`, `fix(hooks)!:` or any type with `!`, or a body line starting `BREAKING CHANGE:` | major from `1.0.0` onward (`1.4.2` to `2.0.0`), or minor while on `0.x` (`0.13.0` to `0.14.0`) |
| `feat` | minor (`0.13.0` to `0.14.0`) |
| `fix`, `perf`, `revert`, or a `Revert "..."` subject | patch (`0.13.0` to `0.13.1`) |
| only `docs`, `chore`, `ci`, `test`, `refactor`, `style`, `build` or merge commits | no release |

The largest bump wins.
The workflow then reserves the `vX.Y.Z` tag on the commit, publishes the GitHub Release on that tag, and commits the technical notes to `CHANGELOG.md` on `main`.
A commit that is already at or behind the latest published release never releases again, so re-runs are safe.

Only tags with a published GitHub Release count as released.
If a run stops after reserving its tag, the next run on that commit publishes the same version (`bump=recover`).
A run on a newer commit picks a version past the unpublished tag, and its notes still cover every commit since the last published release.

A pre-release tag (`vX.Y.Z-rc.N`) has lower SemVer precedence than `vX.Y.Z`, so the first release after `v0.14.0-rc.1` graduates to `v0.14.0` unless the commits require a larger bump.
Build metadata (`+...`) is ignored when comparing precedence.

## The first release: v0.13.0

DevKit's automated line starts at `v0.13.0`, after the hand-written `0.12.0` section in `CHANGELOG.md`.
Everything before it stays under `## [Earlier changes]`.

Until a release is published, automatic runs make no release, and manual runs require both `version` and `from_ref` so a default run cannot publish `v0.1.0` across the whole history.
Automatic runs summarize how to cut the baseline instead.
Cut it once by hand:

1. Open **Actions**, select **Release**, and choose **Run workflow** on `main`.
2. Set `version` to `0.13.0`.
3. Set `from_ref` to the last `main` commit that `## [Earlier changes]` already describes: the parent of the commit that merged the release automation.
4. Leave `bump` on `auto`.

The `v0.13.0` notes then cover the release automation and every commit after it.
`from_ref` must be an ancestor of the released commit, must differ from it, and is refused once any release is published.
From then on, releases run automatically.

## Running a release by hand

Open **Actions**, select **Release**, and run it on `main`.
CI must have passed on the commit.
The check walks back past `CHANGELOG.md`-only commits, since those skip CI.

- `bump: auto` releases only when the commits call for it, as above.
- `bump: patch`, `minor` or `major` forces that bump from the latest tag.
  Use `bump: major` or `version: 1.0.0` to graduate from `0.x`.
- `version: X.Y.Z` releases exactly that version.
  It must be newer than the latest tag, or match an unpublished `vX.Y.Z` tag already on the target commit to recover it.

No mode releases a commit that is already released.

If a run fails, use **Re-run failed jobs**.
The publish job publishes a leftover draft with fresh notes, skips a tag that is already published on the same commit, refuses a tag that points at another commit, and never demotes a newer Latest release.
A retry reuses the date of the release it already published, so the release and `CHANGELOG.md` agree.
Release dates are Melbourne calendar dates.

## Pull request release notes

The GitHub Release body is for people who use DevKit.
For each commit, the Release workflow reads the merged pull request named by its trailing `(#123)` suffix and uses that pull request's `## Release Notes` section.
Squash-merge pull requests with GitHub's default `(#123)` subject so their curated notes carry into the release; merge commits are skipped unless breaking, and rebased commits without `(#123)` fall back to the commit subject.

CI runs `scripts/generate-changelog.py check-pr` on every pull request, and again when its title or body is edited.
It checks the pull request's effective squash commit, so every `feat`, `fix`, `perf`, `revert` or breaking pull request needs a populated `## Release Notes` section:

- Group plain-language bullets under `### Breaking Changes`, `### New`, `### Improved`, `### Security` or `### Fixed`, with optional `### Highlights`.
- Match the bump: `### Breaking Changes` on and only on breaking pull requests, `### New` or `### Improved` on `feat`, `### Improved` on `perf`, and `### Fixed` or `### Security` on `fix` and `revert`.
- Write `None` only for an internal-only fix or a pull request that makes no release.
- Leave out raw `#123` references and Conventional Commit prefixes.

`fix` and `perf` commits scoped only to `ci`, `docs`, `test`, `tests`, `deps` or `build` are internal and stay out of the release body.
`scripts` is not internal, because DevKit's scripts are tools people run.

A pull request without the section falls back to a legacy `Release note:` line, then to the commit itself.
A pull request the workflow cannot read also falls back to its commit, so a GitHub API failure never blocks a release.
The body opens with `Released: YYYY-MM-DD`, then Breaking Changes, Highlights, New, Improved, Security and Fixed, without emojis.
It ends with a link to `CHANGELOG.md`.

## CHANGELOG.md

`CHANGELOG.md` is the full technical record, written from every non-bot commit in the release range without emojis.
Each bullet links its pull request and short commit SHA, grouped by technical category:

| Section | Commits |
| --- | --- |
| Breaking Changes | any type with `!`, or a `BREAKING CHANGE:` footer, whose text it uses when present |
| Features | `feat` |
| Performance | `perf` |
| Security | `fix` with the `security` or `sec` scope, or a subject naming a vulnerability, CVE or secret leak |
| Fixes | `fix` (including internal scopes), `revert`, or a `Revert "..."` subject |
| Refactors & Maintenance | `refactor`, `chore`, `build`, `style` |
| Tests | `test` |
| Documentation | `docs` |
| CI | `ci` |
| Other Changes | other non-merge commits |

It leaves out automated `docs(changelog): record vX.Y.Z release notes` commits and merge commits unless they are breaking.
A release with no commits in range reads `General maintenance and stability improvements.`

After publishing, the **Update CHANGELOG.md on main** job inserts `## [X.Y.Z] - YYYY-MM-DD` in descending version order below `<!-- changelog:releases -->`, above `## [Earlier changes]`.
It commits `docs(changelog): record vX.Y.Z release notes` as `github-actions[bot]`, marked `[skip ci]`, and pushes directly to `main`, retrying up to three times when another push lands first.
A changelog that already lists the version stays unchanged.

If the changelog job fails after the release is published, use **Re-run failed jobs** to retry only that job, or add the section locally:

```sh
python3 scripts/generate-changelog.py update --file CHANGELOG.md --version X.Y.Z --from vPREVIOUS --to vX.Y.Z
```

Preview the GitHub Release body with `python3 scripts/generate-changelog.py release --version X.Y.Z --from <tag>`.
Add `--pr-notes-file PR.json` (`{"123": "<pull request body>"}`) to include pull request notes.
`.github/release.yml` groups only the notes from GitHub's **Generate release notes** button.

## Pushing to main

`main` has no ruleset today, so the changelog job pushes with the workflow's `GITHUB_TOKEN` (`contents: write`).
Pushes made with `GITHUB_TOKEN` start no other workflow runs, and `[skip ci]` keeps it that way if that changes.

### Switching to a deploy key

`GITHUB_TOKEN` cannot bypass a ruleset.
If a `main` ruleset that blocks direct pushes is added, push the changelog commit with a deploy key instead:

1. Create a key pair: `ssh-keygen -t ed25519 -N "" -C "devkit changelog" -f changelog-deploy-key`.
2. Add the public key with write access: `gh repo deploy-key add changelog-deploy-key.pub --allow-write --title "CHANGELOG.md"`.
3. Create a `changelog` environment that only `main` can deploy to, and store the private key as its secret: `gh secret set CHANGELOG_DEPLOY_KEY --env changelog < changelog-deploy-key`.
   Then delete both local key files.
4. Add **Deploy keys** to the ruleset's bypass list.
5. In the `changelog` job of `.github/workflows/release.yml`, add `environment: changelog`, lower `permissions` to `contents: read`, and add `CHANGELOG_DEPLOY_KEY: ${{ secrets.CHANGELOG_DEPLOY_KEY }}` to its `env`.
6. In its commit step, load the key before the retry loop and push over SSH:

   ```sh
   deploy_key="${RUNNER_TEMP}/changelog-deploy-key"
   known_hosts="${RUNNER_TEMP}/known_hosts"
   (umask 077 && printf '%s\n' "${CHANGELOG_DEPLOY_KEY}" > "${deploy_key}")
   # GitHub's published ed25519 host key (api.github.com/meta).
   echo "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" > "${known_hosts}"
   export GIT_SSH_COMMAND="ssh -i ${deploy_key} -o IdentitiesOnly=yes -o UserKnownHostsFile=${known_hosts} -o StrictHostKeyChecking=yes"
   ```

   Replace `git_auth push origin HEAD:main` with `git push "git@github.com:${GITHUB_REPOSITORY}.git" HEAD:main`.
7. Update `ReleaseWorkflowChangelogRangeTest` in `scripts/test-generate-changelog.py`, which asserts the job has no environment and pushes with `git_auth`.

## Other repositories

Repositories without their own release automation follow these guardrails, adapted to their stack:

- Title every GitHub release as `<Project> <version>`, never the version alone.
- Release body = the curated changelog bullets for that version, verbatim and in order.
- Attach every shipping artifact (zips, tarballs, checksums, dSYMs as applicable) that downstream clients expect.
- If the repository has its own release doc, follow it; otherwise add a repository-local checklist.
- When a release publishes, verify the tag, assets and notes on GitHub before announcing, and fix mismatches immediately.
- npm releases: assume login is already set up; publishing may require the user's 6-digit OTP, so ask for the code rather than reading it from any store.

[update-changelog.md](update-changelog.md) covers curating `CHANGELOG.md` by hand in those repositories.
