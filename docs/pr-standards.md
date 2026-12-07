---
summary: 'Full PR, commit, review-fixup, and dependency-bump playbook behind the Git + PRs rules in AGENTS.MD.'
read_when:
  - Writing a commit message or PR body.
  - Splitting work into PRs or commits.
  - Responding to review or bumping a dependency.
---
# PR Standards — Full Playbook

Canonical PR/commit/review practice for all coding agents (Claude Code, Codex, Antigravity).
Distilled from Kubernetes contributor guides (pull-requests, release-notes) and Home Assistant core agent skills (raise-pull-request, ha-review, bump-dependency), adapted to Ryan's solo + upstream-contribution workflow.
AGENTS.md carries the short rules; this doc is the detail behind them.

## PR scope and size

- One logical change per PR. Two independent concerns = two PRs.
- Prefactoring is its own PR (or at minimum its own commit): if a feature needs restructuring first, land the restructure separately, then the feature. Reviewers must never untangle "moved code" from "changed code" in one diff.
- Drive-by fixes found while implementing (bad names, dead code, unrelated bugs) go to a separate PR or a GitHub issue — never into the feature diff.
- Many small PRs beat one monolith. A PR too big to review in ~30 minutes should be split.
- Never open repo-spanning mechanical PRs (mass lint fixes, global rename, search/replace) without prior agreement from the repo owner/maintainer. If agreed, state in the PR body exactly how the edit was generated so reviewers can reproduce it.

## Commits

- Subject: conventional commits `{type}({scope}): {description}`. Types: feat, fix, test, refactor, perf, docs, style, chore, ci, build, revert. No others. Imperative mood, ≤72 chars, no trailing period. Test: "If applied, this commit will `<subject>`".
- Body: wrap at 72 chars. Explain WHAT changed and WHY — the commit message is the permanent record; PR comments are not. One-liner commits acceptable only when the why is self-evident.
- Never use GitHub closing keywords (`fixes #N`, `closes #N`, `resolves #N`) or @mentions inside commit messages — keywords misfire on cherry-picks and forks, mentions spam on every rebase. Put `Fixes #N` in the PR body instead.
- Commit sequencing: group logically distinct ideas into separate commits (prefactor / feature / tests can be separate). Avoid both extremes — one giant commit and 25 fragment commits.

## Review-fixup protocol

- While a PR is under review, push fixes as NEW commits — never force-push a rewrite mid-review. The reviewer diffs only the new commit instead of re-reading everything.
- Squash before merge, not before: "sausage" commits (fixups, review responses, `fix test`, `address comments`) get squashed once the PR is approved. "Layers" (independent changes building to one goal) stay separate.
- Squashing auto-fix/formatter commits before the FIRST push is fine and expected (pre-push hygiene). The no-rewrite rule starts when review starts.

## Receiving review

Every review finding, from a person, a bot or autoreview, gets a verdict before any code changes: wrong, out of scope, low-value niche edge case, or in scope.
A finding is **in scope** only when this PR introduced or changed the behaviour it describes, or exposed it on a new path, and it represents a real bug or risk in the intended flow. Code the diff only moved, renamed or reformatted keeps its old behaviour, so its findings stay out of scope.

- Wrong: leave the code as it is and reply with the evidence that disproves it.
- Out of scope: leave the code as it is. Reply with the evidence, such as `base=$(git merge-base "$remote/$pr_base" HEAD) && git show "$base:$file"` (with `$remote/$pr_base` set to the PR's fetched base branch) or `git blame`, showing the same behaviour before this branch. When the finding is a real defect, automatically open a follow-up GitHub issue without asking Ryan and link it in the reply. A vulnerability goes through the repository's private security reporting instead, or to Ryan privately when the repository has none; the public reply says only that it was reported privately, once that report has gone through.
- Low-value niche or speculative edge case: leave the code as it is so review loops do not bloat the PR or stall merge. Reply with a short written reason explaining why the edge case is speculative or out of proportion to the PR's goal, react thumbs-down when noisy, automatically open a follow-up GitHub issue without asking Ryan if it is a real defect worth tracking later and link it in the reply, and resolve the thread.
- In scope: fix that finding alone with the smallest change that resolves it. A bug fix starts with the failing test.
- Reply once per finding. A rebuttal to that reply goes on the hand-off list instead of a second reply. Deliver the hand-off list to Ryan at the round cap or at handback, whichever comes first.
- Resolve each thread once its reply or fix has posted, whatever the verdict. In third-party repos, leave maintainers' threads for them to resolve. Resolve with the thread's own `PRRT_` ID from GraphQL `pullRequest.reviewThreads`, not a comment ID:
  `gh api graphql -f query='mutation($id:ID!){resolveReviewThread(input:{threadId:$id}){thread{isResolved}}}' -f id=<thread id>`.
- When a new finding targets code a fix added beyond what its own finding needed, shrink that fix to the smallest version instead of stacking another fix on top.
- Three review-fix rounds at most before the PR opens, and three more after. A round is one review pass, local autoreview included, followed by the code changes answering it. Review the third round's fix delta once, commit it, and hand any findings on that delta to Ryan without another fix. After the third pre-PR round, open the PR with the open findings listed in its body, apart from vulnerabilities, which go to Ryan privately. After the third post-PR round, push, stop changing code, and hand the open findings to Ryan.
- Autoreview reruns over the latest fix delta only and follows the same verdicts.
- React to every comment that carries a finding, from people and bots alike, once its verdict is settled: thumbs-up when it is correct and in scope, thumbs-down when it is wrong or out of scope. The reaction is the bots' training signal, so it goes on comments answered only by a reply too. A review body holding findings with mixed verdicts gets no reaction; its inline comments carry them. In third-party repos, react to bot comments only.
  React with the GraphQL `node_id` field (the numeric REST `id` fails) from `gh api repos/OWNER/REPO/pulls/N/comments`, `.../issues/N/comments` or `.../pulls/N/reviews`:
  `gh api graphql -f query='mutation($id:ID!,$c:ReactionContent!){addReaction(input:{subjectId:$id,content:$c}){reaction{content}}}' -f id=<node_id> -f c=THUMBS_UP` (or `THUMBS_DOWN`).

## PR body

- Use the repository's PR template; without one, use the global default for the change type ([github-intake.md](github-intake.md)).
- Plain English: what was broken, what this fixes, test plan. Reference the linked issue (`Fixes #N` here, not in commits).
- Release note: any user-visible change (CLI/API/UI/config/behaviour/perf/deprecation/security fix) gets plain-language release notes written for users, not developers ("Fixed X not updating when Y" — not "refactored coordinator"). In repositories with automated release-note checks (such as DevKit and Auger-Tizen), fill in `## Release Notes` with explicit category subheadings (`### Breaking Changes`, `### New`, `### Improved`, `### Security`, or `### Fixed`, plus optional `### Highlights`) for every `feat`, `fix`, `perf`, `revert`, or breaking pull request (including breaking `build!:` changes), and do not edit `CHANGELOG.md` by hand. In repositories without automated changelog generation, add one past-tense sentence in the PR body and update `CHANGELOG.md` under `[Unreleased]`; non-breaking tests, build, and internal-only fixes need no release note.
- Breaking change or deprecation: dedicated section stating (1) what breaks, (2) how users fix/migrate, (3) why it was necessary. Include "action required" phrasing when the user must do something.
- Mechanical/AI-bulk edits: state how the change was generated.
- Never create draft PRs.

## Verification before PR (pipeline order)

Run in order; STOP and report on any failure — never create the PR on a red step:

1. Establish merge-base against the target branch; diff from merge-base, not HEAD~n.
2. Run the repo's lint/format hooks scoped to changed files. Commit any formatter-generated changes as their own commit.
3. Run tests for the touched scope. Failing tests = stop.
4. Diff hygiene: confirm the final diff touches ONLY intended files (especially after codegen/regeneration steps).
5. Grep for each new symbol added (additive-diff verify) and for the OLD value of anything updated (count/version/date) across the whole scope.
6. Secrets scan over everything the PR ships, not just what is currently staged: `git diff <merge-base>..HEAD | grep -iE 'key|secret|token|password'` — any match, stop. (The staged-only variant misses secrets already committed on the branch.)

## Checklist honesty

- When a PR template has checkboxes, tick ONLY items actually verified in this session. Items requiring human judgment ("I understand the code", "manually tested on hardware", "generated code carefully reviewed") stay unchecked, flagged in the handoff for Ryan.
- Report after PR creation: PR URL, what passed/failed, which boxes were left unchecked and why, what Ryan must do.

## Work tracking

- GitHub Issues are the task source of truth for planned, multi-session, or backlog work; use user-level GitHub Projects for work tracking, and GitHub for branches, PRs, reviews, and CI.
- Small fixes that fit in one focused PR do not require an issue. Automated dependency PRs are exempt unless they require manually scoped work.
- For a multi-phase build, plan GitHub-first: create or update the fewest independently deliverable issues, present the breakdown to `/Council`, and wait for approval before writing code.
- After approval, implement one issue per feature branch (`fix/123-short-description` or `cursor/123-short-description`) and PR with `Fixes #123` in the PR body (direct-fix branches use normal conventional naming without a fabricated issue).
- Update issue checklists for verified work, without using checklist completion as a merge gate (PRs and required CI are implementation truth). Keep issue and PR state aligned with reality, and close issues after implementation merges or deliberate abandonment.

## Contributing to upstream/external repos

- Read the upstream's PULL_REQUEST_TEMPLATE.md and CONTRIBUTING doc from the repo at PR time — never hardcode or reconstruct a template from memory; they change.
- Preserve template structure exactly: all type-of-change options stay listed, exactly one gets `[x]`. Remove sections only when the template says to.
- PR title doubles as the release-notes entry on many upstreams (HA does this): write it as a complete, specific sentence fragment — "Fix Hikvision NVR binary sensors not being detected", not "fix sensors".
- AI policy compliance: check whether the upstream requires AI-assistance disclosure (k8s does — one sentence in the PR body) or bans AI co-author trailers (k8s bans them). Where banned, strip `Co-Authored-By: Claude` and similar trailers before pushing. You must be able to explain every line; if you can't explain it, don't submit it.
- Respond to upstream review comments substantively and specifically; never paste generated boilerplate replies.
- Small focused PRs, no repo-wide formatting, no fork-only CI in upstream PRs (existing PowerSync rule — applies to all upstreams).

## Confirming a published review fix

Before replying that a fix landed, run `"$HOME/Metisary/Enviroment/config/scripts/pr-head-check" OWNER/REPO NUMBER FULL_FIX_SHA` or read the open PR and compare its current full head SHA using the host's PR tools.
For a notification, use the commit named by the event.
Continue only when the open PR matches that commit.
If the push failed or the head lookup failed, resolve that first.
For a stale notification, read the current PR once and act only on outstanding work.
The [quota fallback](agent-operations.md#github-actions-quota-fallback) covers local CI evidence for that same commit.

## Reviewing PRs (agent as reviewer)

- Review dimensions: correctness/bugs, style consistency with surrounding code, performance, security, test coverage, docs updated.
- Verify findings before reporting: for each candidate finding, re-check it against the actual code (spawn parallel verification subagents when available). Report only findings that survive. Plausible-but-wrong findings are worse than silence.
- Don't praise what's fine; report only what needs attention.
- Output format: one line per finding — `[CRITICAL|PROBLEM|SUGGESTION] file:line — issue`. End with a verdict: approve / request changes / comment.
- Check whether prior review comments were actually addressed before adding new ones.
- Report findings that are [in scope](#receiving-review). Put real out-of-scope defects under one closing "Outside this PR" note, for the receiving agent to file as GitHub issues.
- Review-only means review-only: never push changes while acting as reviewer.

## Dependency-bump PRs

- One package (or one tightly-coupled set) per PR. Title: `chore(deps): bump <package> to <version>` (own repos) or the upstream's convention.
- Resolve the real release tag programmatically — GitHub tag formats are inconsistent (`v1.2.3` / `1.2.3` / `release-1.2.3`); never guess compare URLs.
- PR body links the changelog or compare view between old and new versions.
- After regenerating lockfiles/requirements, verify the diff contains only the intended manifest + generated files.
- Run tests for everything that consumes the bumped package, not just the build.

## Merging and closeout

- Own-repo changes are hands-off from code to merge and cleanup: once local checks and autoreview pass on an own-repo feature branch, automatically commit, push, and open the PR without asking Ryan whether to push or create it, immediately run `babysit-pr`, address and resolve every reviewer and bot comment (within the 3-round cap), and squash-merge automatically via GitHub's native squash merge once required CI (or verified [quota fallback](agent-operations.md#github-actions-quota-fallback)) is green, every review thread is resolved, and the branch is not `BEHIND` or `DIRTY`.
- Never auto-push or auto-merge upstream/third-party repositories or tasks the user explicitly marked local-only / review-only / do-not-merge; report those as ready once the gate is green.
- Agents never bypass branch protection.
- When GitHub refuses jobs because of Actions billing, spending limits or exhausted minutes, automatically run equivalent validation under the [quota fallback](agent-operations.md#github-actions-quota-fallback).
  Do not ask Ryan to fix billing or approve local checks; use the recorded local evidence for already-authorized delivery where repository protections permit, without calling hosted checks green or bypassing protections.
- Immediately after merge (before reporting done), complete full closeout and verify with `~/Metisary/Enviroment/config/scripts/pr-closeout-check --branch <branch> [--worktree <path>] [--scratch <path>]`:
  1. Unwatch the PR if a watch is still active.
  2. Delete the remote and local task branch.
  3. Remove the task worktree (when T3 Code owns the active worktree and removing it in-place would break the live session's cwd, settle via `t3_thread_organize` or let `~/Metisary/Enviroment/config/scripts/agent-sweep --apply` clean it once idle).
  4. Delete any task scratch folder under `~/Metisary/Enviroment/scratch/<tool>/`.
  5. Fast-forward the main checkout's default branch (`git pull --ff-only`).
- When a current pull request conflicts with its base, the scoped repair automation merges the base into the existing branch without rebasing or force-pushing.
  The detector revalidates the exact head and base revisions, posts the `cursor-merge-conflict-repair` marker comment, and Cursor acts only on that marker in the configured repositories.
  Close the pull request only when it is superseded, unsafe to repair mechanically, or explicitly abandoned.
