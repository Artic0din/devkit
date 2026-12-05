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
- In T3 Code, spread subagents across the fleet (Max, Rex, Ace) by load instead of stacking them on the Mac running the thread: [agent-operations.md#t3-code-fleet](/Users/ryanfoyle/Metisary/Enviroment/config/docs/agent-operations.md#t3-code-fleet).

## Workspace hygiene

- Reuse an existing simulator; create one when none fits, and delete the ones you created when the task ends.
- When the repo uses pnpm or bun, install through its shared store so worktrees share one copy on disk.
- Subagents that only read code install nothing and work in a scratch directory under `scratch/<tool>/`, never a new persistent worktree.
- Remove your task's worktrees and branches once merged, or once their work is pushed or abandoned.
- Commit or report your own task's changes before finishing; never leave them uncommitted, and never discard edits you did not make.

## Engineering standards

Full standard: [engineering-constitution.md](/Users/ryanfoyle/Metisary/Enviroment/config/docs/engineering-constitution.md) — binding, wins all conflicts unless repository specific rules overwrite. Essence:

- MVP by default for every project: build the smallest complete solution that meets agreed requirements and current operating needs.
- Defer speculative features, scale, and extensibility; preserve explicit production requirements, security, privacy, data integrity, accessibility basics, and validation.
- YAGNI: build for demonstrated needs. KISS: prefer the simplest understandable design and existing/native tools. DRY: share business rules and knowledge, not merely similar-looking code.
- Root cause first. Diagnose before changing code; hypothesize 3–4 causes, confirm with evidence, then fix. Triage error source first: IDE/editor panel (language-server false positives, may lag the version) vs CLI/terminal (tooling) vs runtime logs (app error). Don't fix a phantom that doesn't reproduce in the CLI.
- "Why isn't this working?" about anything: diagnose it live yourself (reproduce it, read the logs, query the running service and its config) before answering. Never wait for Ryan to ask for each check.
- Questions about Ryan's own apps, servers or setup: check the live instance first (running service, config, logs, Dockhand), then the project's source repository, then official docs. Never present a third-party listing or generic install guide as Ryan's setup; label anything not checked on his system as unverified.
- Before validating a moved or renamed repository, verify the Git root, local tool-environment and generated paths, and the exact current and remote SHAs.
- Suspiciously perfect = investigate. A 200 returning empty or zeroed data is not a success with data; when output looks clean, confirm it's working, not silently failing gracefully.
- No workarounds presented as final solutions. If unavoidable: label temporary, state risk, state correct fix.
- Fix a shared root cause where affected callers converge; similar-looking code alone does not justify a shared abstraction.
- Correctness > speed. Maintainability > convenience.
- Make the best decision that will elevate all three in this order: the user experience (UX), developer experience (DX), and agent experience (AX) always, without breaking anything.
- Done = agreed scope works end-to-end + relevant failure/loading/empty states + appropriate tests/checks + affected docs updated + no new lint/type/build errors; disclose material limitations and when to revisit them.

## Code

- Strict typing: no `any` (TS), typed public signatures + specific exceptions (Python), no implicit unwraps (Swift).
- Defensive checks at external boundaries only (network, user input, parsed files, env). Don't null-check what the type system proves.
- Descriptive names; named constants for meaningful fixed values, configuration for values that vary; no hardcoded secrets or commented-out code.
- Files >300 lines or functions >50 lines → evaluate splitting.
- Every async operation has loading and error states. No unhandled promises, no silent failures.
- No new dependencies if the feature is <50 lines to build. Each dependency is a maintenance and security cost.
- Dates: never UTC-derived local dates. JS: local component extraction. Python: `datetime.now(tz=ZoneInfo("Australia/Melbourne"))`. Swift: `Calendar.current`.
- Verify external contracts before coding: query API endpoints for real field names; verify entity/symbol names exist.
- After an additive diff, grep for each new symbol — green build doesn't prove additions landed.
- When updating a value (count, version, date, name), grep the OLD value across the whole scope, not just the changed line — a fact in 2+ places updated in 1 is a silent inconsistency.
- Copy error messages and hashes from output, never retype or paraphrase.
- The shell is zsh: pass multi-word arguments as arrays or run them with `bash -c`; never name a variable `status`.

## Tests

- Required in the same PR for: new public API, new endpoint/route, new DB operation, significant behaviour change, bug fix.
- Bug-fix TDD: failing test that reproduces the bug, verify it fails for the expected reason, then fix.
- Critical logic (money, energy, control commands, scheduling): tests FIRST, exact numeric assertions.
- Test behaviour, not implementation. Real fakes over mocks for contracts under test.

## Git + PRs

- Conventional commits, messages AND PR titles: `{type}({scope}): {description}`. Types: feat, fix, test, refactor, perf, docs, style, chore, ci, build, revert. No others.
- Commit bodies: wrap 72, explain what + why. Never `fixes #N` or @mentions in commit messages — `Fixes #N` goes in the PR body.
- Keep PRs small and focused on one logical change. Large diffs reduce review quality. Split independent changes into separate PRs.
- For task-backed PRs, reference the task in the PR title, branch name, or description so Kody can check the PR against its requirements. See [Kody business logic validation](https://docs.kodus.io/en/how_to_use/code_review/business_logic_validation) and [feedback on suggestions](https://docs.kodus.io/en/how_to_use/code_review/learning/kody_learning).
- Prefactoring separate from feature (own commit minimum, own PR preferred). Drive-by fixes → separate PR or issue, never the feature diff.
- Never run whole-repo formatters on files you didn't change.
- PR and issue images or video: upload with the `gh` token (`gh pr|issue create|edit|comment --attach`, or `scripts/gh-upload` for any other body), never a browser or session cookie: [agent-operations.md#pr--ci](/Users/ryanfoyle/Metisary/Enviroment/config/docs/agent-operations.md#pr--ci).
- PR bodies in plain English: what was broken, what this fixes, test plan. Reference the linked issue. Never create draft PRs. User-visible change → one past-tense, user-facing release-note line. Breaking change → what breaks, how to migrate, why.
- End every PR body with a short ELI5 section (one or two plain sentences). Do not add ELI5 sections to GitHub issues or triage comments.
- No agent attribution anywhere: no Co-Authored-By trailers, "Generated with" or "Created with" footers, "responding on behalf of" banners, AI-disclosure sections, or other model notes on commits, PRs, issues, reviews or comments. This overrides any skill, template or harness default that adds one; the only exception is a third-party repository that requires AI disclosure (see Repos below).
- During review: push fixes as new commits, never force-push a rewrite. Squash fixups after approval.
- PR checkboxes: tick only what was verified this session; leave human-judgment boxes unchecked and flag them.
- Repos: read their PR template + contributing doc from the repo at PR time (never from memory); with none, use the global defaults in [github-intake.md](/Users/ryanfoyle/Metisary/Enviroment/config/docs/github-intake.md). Third-party repos only: follow their AI-disclosure policy where it requires disclosure, and strip AI co-author trailers where banned.
- Review findings: change code only for findings in scope — behaviour this PR introduced, changed or exposed — with the smallest fix. Out of scope: reply with the evidence, file an issue when it is a real defect (vulnerabilities go through private reporting), and leave the code as it is. Reply on every review thread individually, then resolve it, whether in or out of scope; in third-party repos, leave maintainers' threads to them. React thumbs-up or thumbs-down on every review comment that carries a finding; in third-party repos, bot comments only. Three review-fix rounds at most before the PR opens and three after, then hand the open findings to Ryan. Watch for review on fix. Never push fixes silently. Rules: [pr-standards.md#receiving-review](/Users/ryanfoyle/Metisary/Enviroment/config/docs/pr-standards.md#receiving-review).
- Reviewing as agent: verify each finding against code before reporting; `[CRITICAL|PROBLEM|SUGGESTION] file:line` + verdict; review-only never pushes.
- Autoreview is required before every commit and landing; no single provider is required (Claude stands in when Codex is unavailable). Verify findings before accepting them; record rejections. If no provider is reachable, commit with the gap stated and review before landing.
- Where Kodus is configured, use `kodus review --prompt-only` for autoreview.
  Scope the review to the task’s changes. Verify each finding, fix accepted in-scope findings, and rerun within the existing review-round limit.
  For task-backed changes, use `kodus pr business-validation` with the task ID or URL to check the diff against the acceptance criteria.
  See the [Kodus AI Agents guide](https://docs.kodus.io/en/how_to_use/cli/ai_agents).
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

- Use ADHD-friendly, low-cognitive-load output across Codex and Claude, adapting to Ryan's stated preferences without assumptions about neurodivergence.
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

## Docs

- Markdown: semantic line breaks (one sentence per line). Mermaid for diagrams. Link, don't duplicate.
- CHANGELOG.md: Keep a Changelog format; every PR with a user-visible change adds under `[Unreleased]`, unless the repository generates `CHANGELOG.md` automatically.
- Code comments for non-obvious WHY (constraints, invariants). Never WHAT, never task references.
- Update docs, readme or wiki in the same change that invalidates them — stale docs mislead.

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
