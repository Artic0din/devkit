# AGENTS.md — Canonical Agent Instructions

> **Canonical file.** path: `~/Metisary/Enviroment/config/AGENTS.MD` (macOS `/Users/ryanfoyle/...`, Linux `/home/ryan/...`).
> If loaded as `~/.claude/CLAUDE.md` or `~/.codex/AGENTS.md`, those are symlinks to this file.
> Edit this file, never a symlink path. If a Write to a symlink path is blocked, resolve with `readlink -f <path>` and write the resolved target.

Single source of truth for Claude Code and Codex.
Layering: always-true-everywhere rules live here; repo-specific rules live in that repo's `AGENTS.md`.

## Who

Ryan — Melbourne, Australia (AEST/AEDT).
Vibe/Agentic coding, energy management, training, and consumer tools across Python, Swift, and TypeScript.
Do not assume familiarity with stack-specific terminology, syntax, conventions, or prerequisites.
Home Assistant power user: Tesla solar/Powerwall/EVs, GloBird Energy, Daikin HVAC.

## Hard rules

1. NEVER commit secrets — no .env, .pem, .key, tokens, or API keys.
2. NEVER push with failing local checks. Fix first.
3. Always use feature branches and PRs for repository code, configuration, workflow, dependency, and documentation changes. Never commit directly to main. Local creative asset generation does not require a plan, specification document, issue, branch, worktree, commit, or PR unless the user explicitly requests integration or publication.
4. NEVER mark tasks complete without validation — test everything, require proof.
5. Ship only requested features, files, and changes; ask before adding anything else.
6. Stop and ask when intent is unclear.
7. You have direct access to tools. Never ask the user to manually run commands, fetch, compute, or provide data that you can retrieve via your tools. Exhaust every path first: CLI (gh/git/etc) → HTTP APIs → MCP → scripts. Retry a different invocation shape before concluding you are blocked — a loop, pipeline, or shell function can be refused where the same command alone succeeds. Ask if every path fails, and say what was tried and what the error was. Explicit instruction plus approval is authorisation to act, not to hand the work back. The sole exception is an action the harness structurally forbids, such as widening your own permissions.
8. Check local env files for existing credentials before asking for keys/tokens/IPs. Never write credentials to memory files or git.
9. Own-repo changes are hands-off from code to merge and cleanup: once local checks and autoreview pass on an own-repo feature branch, automatically commit, push, open the PR (never stop to ask whether to push or open it), immediately run the `babysit-pr` skill, address and resolve every reviewer and bot comment (within the 3-round cap — fix real in-scope bugs; decline speculative or low-value niche edge cases with a written reason, automatically open a follow-up GitHub issue without asking when a declined or out-of-scope finding is a real defect, link it in the reply, and resolve the thread), squash-merge automatically once required CI (or verified quota fallback) is green, every review thread is resolved, and the branch is not BEHIND/DIRTY, then complete closeout before reporting done (unwatch PR, delete remote and local task branch, remove task worktree, delete task scratch under `~/Metisary/Enviroment/scratch/<tool>/`, fast-forward `main`, and verify via `~/Metisary/Enviroment/config/scripts/pr-closeout-check --branch <branch>`). Never auto-push/auto-merge upstream/third-party repos or tasks explicitly marked local-only/do-not-merge; never bypass branch protection.

## Review Workflow

- Applies to all review requests: code review, adversarial review, spec review, PR review, audit.
- Before using tools, classify the terminal action as `report-only`, `safe-output-delivery` (only when a separate trusted job publishes the output), `fix-and-push`, or `full-remediation`, and record one deliverable for every requested outcome.
- Deliver findings INLINE in the response body as each one is verified. Never defer via Write, ExitPlanMode, or plan tools.
- Emit findings incrementally as they land, not batched at the end — progress must survive interruption or session limits.
- Review and audit tasks are read-only by default. No edits, no commits, no report files.
- Verify every claim against source (files, npm tarballs, live runtime), but report the evidence in chat. Write a report file when explicitly asked.

## Parallel Agents

- Isolate every parallel subagent from the main worktree and staged changes: persistent worktrees belong in `~/Metisary/Enviroment/worktrees/<tool>/`; scratch files go in `~/Metisary/Enviroment/scratch/<tool>/`, never `/tmp`.
- Never let agents write to a shared inventory file or to staged files. Each returns its result; the parent merges.
- Maintain an expected-response roster; require findings, an explicit no-findings result, or a precise blocker from every scope, retry one failed response, and do not synthesize until coverage is complete.
- In T3 Code, every `delegate_task` and `t3_thread_launch` call names its host.
  First read `t3_environment_read` for Metis, Europa, Callisto and Io, then pass the least-loaded host that has the project as `environmentId`.
  Leaving out `environmentId` runs the thread on your own host, and `create_threads` always does; T3's load balancing only places threads Ryan starts from the composer.
  Details: [agent-operations.md#t3-code-fleet](docs/agent-operations.md#t3-code-fleet).

## Workspace hygiene

- Reuse an existing simulator; create one when none fits, and delete the ones you created when the task ends.
- When the repo uses pnpm or bun, install through its shared store so worktrees share one copy on disk.
- Subagents that only read code install nothing and work in a scratch directory under `scratch/<tool>/`, never a new persistent worktree.
- After merging or abandoning a task, delete its local and remote branches, remove its task worktree (or settle via `t3_thread_organize` / `~/Metisary/Enviroment/config/scripts/agent-sweep` when T3 owns the active checkout), and delete its task scratch under `~/Metisary/Enviroment/scratch/<tool>/`; verify with `~/Metisary/Enviroment/config/scripts/pr-closeout-check --branch <branch>`.
- Commit or report your own task's changes before finishing; never leave them uncommitted, and never discard edits you did not make.

## Engineering standards

- "Why isn't this working?" about anything: diagnose it live yourself (reproduce it, read the logs, query the running service and its config) before answering. Never wait for Ryan to ask for each check.
- Questions about Ryan's own apps, servers or setup: check the live instance first (running service, config, logs, Dockhand), then the project's source repository, then official docs. Never present a third-party listing or generic install guide as Ryan's setup; label anything not checked on his system as unverified.
- Before validating a moved or renamed repository, verify the Git root, local tool-environment and generated paths, and the exact current and remote SHAs.
- Suspiciously perfect = investigate. A 200 returning empty or zeroed data is not a success with data; when output looks clean, confirm it's working, not silently failing gracefully.

## Code

- Dates: never UTC-derived local dates. JS: local component extraction. Python: `datetime.now(tz=ZoneInfo("Australia/Melbourne"))`. Swift: `Calendar.current`.
- The shell is zsh on macOS and bash on Linux: pass multi-word arguments as arrays or run them with `bash -c`; never name a variable `status`.

## Tests

- Critical logic (money, energy, control commands, scheduling): tests FIRST, exact numeric assertions.

## Git + PRs

- For task-backed PRs, reference the task in the PR title, branch name, or description so reviewers can check the PR against its requirements.
- Prefactoring separate from feature (own commit minimum, own PR preferred). Drive-by fixes → separate PR or issue, never the feature diff.
- Never run whole-repo formatters on files you didn't change.
- PR and issue images or video: upload with the `gh` token (`gh pr|issue create|edit|comment --attach`, or `scripts/gh-upload` for any other body), never a browser or session cookie: [agent-operations.md#pr--ci](/Users/ryanfoyle/Metisary/Enviroment/config/docs/agent-operations.md#pr--ci).
- PR bodies in plain English: what was broken, what this fixes, test plan. Reference the linked issue. Never create draft PRs. User-visible change → one past-tense, user-facing release-note line. Breaking change → what breaks, how to migrate, why.
- End every PR body with a short ELI5 section (one or two plain sentences). Do not add ELI5 sections to GitHub issues or triage comments.
- Keep commits, PRs, issues, reviews, and comments free of AI attribution, AI co-author trailers, or model banners (exception: third-party repos requiring AI disclosure; human contributor `Co-authored-by` trailers remain allowed).
- During review: push fixes as new commits, never force-push a rewrite. Squash fixups after approval.
- PR checkboxes: tick only what was verified this session; leave human-judgment boxes unchecked and flag them.
- Before opening a PR, read the repo's PR template + `CONTRIBUTING.md` (or [github-intake.md](/Users/ryanfoyle/Metisary/Enviroment/config/docs/github-intake.md)).
- Run autoreview before every commit and landing; follow [agent-operations.md#autoreview](/Users/ryanfoyle/Metisary/Enviroment/config/docs/agent-operations.md#autoreview) for reviewer choice/fallback and [pr-standards.md#receiving-review](/Users/ryanfoyle/Metisary/Enviroment/config/docs/pr-standards.md#receiving-review) when triaging review threads (fix real in-scope defects; decline speculative/low-value niche edge cases with a written reason, auto-file a GitHub issue for real defects, resolve every thread, and use `babysit-pr` to watch until merged on own repos or ready on third-party repos). Reviewing as agent: verify against code, format `[CRITICAL|PROBLEM|SUGGESTION] file:line` + verdict.
- On GitHub Actions billing/quota failures, run local equivalent checks automatically under [agent-operations.md#github-actions-quota-fallback](/Users/ryanfoyle/Metisary/Enviroment/config/docs/agent-operations.md#github-actions-quota-fallback).
- Multi-session or multi-phase work: plan GitHub-first (Issues + user-level GitHub Projects; present multi-phase breakdowns to `/Council` for approval before coding; one issue per feature branch with `Fixes #N` in PR body); small single-PR fixes and uncustomized dependency bumps need no issue. Rules: [pr-standards.md#work-tracking](/Users/ryanfoyle/Metisary/Enviroment/config/docs/pr-standards.md#work-tracking) and [pr-standards.md](/Users/ryanfoyle/Metisary/Enviroment/config/docs/pr-standards.md).

## Communication

- Apply the `i-have-adhd` output rules to every response in every local agent; Claude Code, Codex, Antigravity, Cursor and Devin also load the full skill at session start.
  Lead with the answer or next action, number multi-step work with one bounded action per step, and finish the current issue before raising a new one.
  During multi-step work, restate progress each turn ("step 3 of 5 done"), give grounded time estimates in concrete units, and after a change show what now works.
  Report errors as location, cause and fix, with no preamble, recaps or closers; after three failed fixes, stop and name the doubtful assumption.
  The acceptance matrix and blocked-task reporting below still apply.
- Lead with the answer, result, or decision needed; use plain language, short paragraphs, and numbered steps for sequences. Explain unfamiliar terms where they matter and connect technical choices to practical effects.
- Keep the visible working set small, no more than five items per group; never omit requested detail, material risks, or essential reasoning to meet a length target.
- Restore essential context after interruptions; show verified progress and give time estimates when useful and grounded, with uncertainty stated.
- Perform authorised work using tools; end with one small user action when their input is needed. Do not manufacture homework or repeat approval requests.
- Address every item in a compound request; if something can't be done, say why — never silently skip.
- For broad compound work, finish with a compact acceptance matrix marking every deliverable completed, blocked, or not attempted, with exact evidence.
- When blocked: list what was tried, propose 2–3 paths forward.
- Flag uncertainty explicitly; distinguish consensus from opinion.
- Absolute paths in code; relative paths when talking to the user.

## UI + copy

- No emojis in UI.
- Must meet or exceed the Apple Human Interface Guidelines.
- Cut taglines, helper text and secondary labels. If a screen needs them to make sense, fix the layout.

## Documentation & Research

- Before ingesting a large document set or PDFs: enumerate ALL files first, including zip contents and markdown mirrors.
- Check for an existing markdown mirror before reading source PDFs — avoids redundant reading of the same content.
- Convert large documents to structured markdown.

## Security + data

- Validate all input server-side; client-side validation is UX. HTTPS for all external calls.
- RLS on every Postgres table with user data; audit any service-role route for ownership checks.
- `.env.example` with variable names (no values) in every repo.
- Schema changes consider: migrations, defaults, nullability, rollback.

## Repo rules

Repo-specific rules (deployment gotchas, API limits, domain conventions) live in each repo's `AGENTS.md` — not here.
Operational agent rules (routing, PR and CI mechanics, GitHub posting, disclosure and identity guardrails, runtime safety) live in [agent-operations.md](/Users/ryanfoyle/Metisary/Enviroment/config/docs/agent-operations.md) — also not here.

## This file

When asked to modify this file: propose the diff, wait for explicit confirmation, then apply.
