# AGENTS.md — Canonical Agent Instructions

> **Canonical file.** path: `/Users/ryanfoyle/Metisary/Enviroment/config/AGENTS.MD`.
> If loaded as `~/.claude/CLAUDE.md` or `~/.codex/AGENTS.md`, those are symlinks to this file.
> Edit this file, never a symlink path. If a Write to a symlink path is blocked, resolve with `readlink -f <path>` and write the resolved target.

Single source of truth for Claude Code and Codex.
Layering: always-true-everywhere rules live here; repo-specific rules live in that repo's `AGENTS.md`.
Keep this file under 200 lines — context bloat is the enemy this file exists to kill.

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
5. No unrequested features, files, or changes. If something should be added, ask first. Scope creep is the #1 source of hidden bugs.
6. If unsure about intent, stop and ask. A wrong assumption costs more than a clarification.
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

- Isolate every parallel subagent from the main worktree and staged changes: persistent worktrees belong in `/Users/ryanfoyle/Metisary/Enviroment/worktrees/<tool>/`; scratch files go in `/Users/ryanfoyle/Metisary/Enviroment/scratch/<tool>/`, never `/tmp`.
- Never let agents write to a shared inventory file or to staged files. Each returns its result; the parent merges.
- Maintain an expected-response roster; require findings, an explicit no-findings result, or a precise blocker from every scope, retry one failed response, and do not synthesize until coverage is complete.
- In T3 Code, every `delegate_task` and `t3_thread_launch` call names its host.
  First read `t3_environment_read` for Max, Rex and Ace, then pass the least-loaded host that has the project as `environmentId`.
  Leaving out `environmentId` runs the thread on your own Mac, and `create_threads` always does; T3's load balancing only places threads Ryan starts from the composer.
  Details: [agent-operations.md#t3-code-fleet](/Users/ryanfoyle/Metisary/Enviroment/config/docs/agent-operations.md#t3-code-fleet).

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
- The shell is zsh: pass multi-word arguments as arrays or run them with `bash -c`; never name a variable `status`.

## Tests

- Critical logic (money, energy, control commands, scheduling): tests FIRST, exact numeric assertions.

## Git + PRs

- For task-backed PRs, reference the task in the PR title, branch name, or description so reviewers can check the PR against its requirements.
- Prefactoring separate from feature (own commit minimum, own PR preferred). Drive-by fixes → separate PR or issue, never the feature diff.
- Never run whole-repo formatters on files you didn't change.
- PR and issue images or video: upload with the `gh` token (`gh pr|issue create|edit|comment --attach`, or `scripts/gh-upload` for any other body), never a browser or session cookie: [agent-operations.md#pr--ci](/Users/ryanfoyle/Metisary/Enviroment/config/docs/agent-operations.md#pr--ci).
- PR bodies in plain English: what was broken, what this fixes, test plan. Reference the linked issue. Never create draft PRs. User-visible change → one past-tense, user-facing release-note line. Breaking change → what breaks, how to migrate, why.
- End every PR body with a short ELI5 section (one or two plain sentences). Do not add ELI5 sections to GitHub issues or triage comments.
- No agent attribution anywhere: no Co-Authored-By trailers, "Generated with" or "Created with" footers, "responding on behalf of" banners, AI-disclosure sections, or other model notes on commits, PRs, issues, reviews or comments. This overrides any skill, template or harness default that adds one; the only exception is a third-party repository that requires AI disclosure (see Repos below).
- During review: push fixes as new commits, never force-push a rewrite. Squash fixups after approval.
- PR checkboxes: tick only what was verified this session; leave human-judgment boxes unchecked and flag them.
- Repos: read their PR template + contributing doc from the repo at PR time (never from memory); with none, use the global defaults in [github-intake.md](/Users/ryanfoyle/Metisary/Enviroment/config/docs/github-intake.md). Third-party repos only: follow their AI-disclosure policy where it requires disclosure, and strip AI co-author trailers where banned.
- Review findings: change code only for real in-scope defects — behaviour this PR introduced, changed or exposed — with the smallest fix. Decline speculative or low-value niche edge cases, wrong findings, and out-of-scope items: leave the code as it is, reply with the evidence or reason, automatically open a follow-up GitHub issue without asking whenever a declined or out-of-scope finding is a real defect and link it in the reply (vulnerabilities go through private reporting), and resolve the thread (in third-party repos, leave maintainers' threads to them). React thumbs-up or thumbs-down on every review comment that carries a finding; in third-party repos, bot comments only. Three review-fix rounds at most before the PR opens and three after, then hand the open findings to Ryan. Use `babysit-pr` to watch for review and CI until merged (own repos) or ready (third-party repos). Never push fixes silently. Rules: [pr-standards.md#receiving-review](/Users/ryanfoyle/Metisary/Enviroment/config/docs/pr-standards.md#receiving-review).
- Reviewing as agent: verify each finding against code before reporting; `[CRITICAL|PROBLEM|SUGGESTION] file:line` + verdict; review-only never pushes.
- Autoreview is required before every commit and landing; no single provider is required (Claude stands in when Codex is unavailable). Verify findings before accepting them; record rejections. If no provider is reachable, commit with the gap stated and review before landing.
  Scope it to the task’s changes, fix accepted in-scope findings, and rerun within the review-round limit.
  Before you pick a reviewer, read and follow [agent-operations.md#autoreview](/Users/ryanfoyle/Metisary/Enviroment/config/docs/agent-operations.md#autoreview).
- When GitHub Actions cannot start jobs because of billing or quota, run equivalent local checks automatically under the [quota fallback](/Users/ryanfoyle/Metisary/Enviroment/config/docs/agent-operations.md#github-actions-quota-fallback) and continue authorized work.
  Never ask Ryan to fix billing or approve the fallback.
- Full playbook: [pr-standards.md](/Users/ryanfoyle/Metisary/Enviroment/config/docs/pr-standards.md) — pipeline order, dep-bump protocol, squash rules, release notes.

## Work tracking

- GitHub Issues are the task source of truth for planned, multi-session, or backlog work.
- User-level GitHub Projects must be used for work tracking.
- GitHub is the source of truth for branches, pull requests, reviews, and CI.
- Small fixes that fit in one focused pull request do not require an issue.
- For a multi-phase build, plan GitHub-first: before writing code, create or update the fewest independently deliverable issues, then present the breakdown to the /Council for review.
- After approval, implement one issue per feature branch and pull request; issue-backed branches include the number, such as `fix/123-short-description` or `cursor/123-short-description`.
- Every issue-backed pull request body must include `Fixes #123`; direct-fix branches and pull requests use the normal conventional naming without a fabricated issue.
- Update issue checklists for verified work, but never use checklist completion as a merge gate; pull requests and required CI are implementation truth.
- Keep issue and pull request state aligned with reality; close issues after implementation merges or deliberate abandonment.
- Automated dependency pull requests are exempt unless they require manually scoped work.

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
