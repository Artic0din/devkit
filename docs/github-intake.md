---
summary: 'Default issue and PR templates, their precedence, and automatic triage of new issues.'
read_when:
  - Creating a GitHub issue or pull request.
  - Triaging an issue, or adopting automatic triage in a repository.
---
# GitHub intake: templates and triage

Canonical defaults for issues, pull requests, and triage live under [`templates/github/`](../templates/github/).
A repository's own files always win; these are the fallback.

| Asset | Default |
| --- | --- |
| Issue forms | `templates/github/ISSUE_TEMPLATE/`: bug report, feature request, maintenance, investigated report |
| PR templates | `templates/github/pull_request_template.md` (general), `PULL_REQUEST_TEMPLATE/bug.md`, `PULL_REQUEST_TEMPLATE/chore.md` |
| Triage playbook | `templates/github/triage/PLAYBOOK.md` |
| Triage workflow | `.github/workflows/issue-triage.yml` (reusable), called by `templates/github/workflows/issue-triage.yml` |

## Precedence

For each item, use the first that exists:

1. **Issue form or template:** the repository's `.github/ISSUE_TEMPLATE/` → the global default for the issue type.
2. **PR template:** the repository's `.github/pull_request_template.md` or `.github/PULL_REQUEST_TEMPLATE/<type>.md` → the global default for the change type.
3. **Triage playbook:** the repository's `.github/triage/PLAYBOOK.md` → the global playbook.
   A local playbook may add policy, such as how duplicates are handled, but the automated outcome set stays fixed.
4. **Label names:** the repository's approved mapping from [#25](https://github.com/Artic0din/devkit/issues/25) → the role names below.

Also honour repository rules in `AGENTS.md` and `CONTRIBUTING.md`, such as a generated changelog or required review sections.

## Creating issues and PRs as an agent

- Pick the form by type: bug, feature, maintenance, or investigated report when the evidence is already gathered.
- `gh issue create --body-file` does not submit a form.
  Write each form field as a `### <field label>` heading, fill every required field, and pass the form's labels explicitly with `--label`.
- For PRs, fill the chosen template and pass it with `--body-file`.
  Tick only what was verified in this session.
- Search existing issues first; a matching issue gets a comment, not a new issue.
- Show the full text and get approval before posting, unless the task already authorises it.

## Triage roles

Triage labels apply to issues, not pull requests.
Until #25 approves final names, the defaults are the role names:

| Role | Default label | Meaning |
| --- | --- | --- |
| pending | `needs-triage` | Waiting for triage, or triage failed and needs a retry |
| needs-info | `needs-info` | Waiting on the reporter |
| ready-for-agent | `ready-for-agent` | Specified well enough for an agent |
| ready-for-human | `ready-for-human` | Needs a human decision or implementation |
| duplicate | `duplicate` | Matches an existing issue; nothing is closed automatically |
| wontfix | `wontfix` | Conflicts with documented scope |

Type labels such as `bug` or `enhancement` are separate and never block triage.
Forms apply only type labels; the workflow adds the repository's configured pending label, so a custom name needs no form edits.

## Automatic triage

Every issue opened in an adopting repository is triaged, whoever opened it and through whichever channel: browser form, `gh`, the API, or an agent.
The one exception is an issue created by another workflow's `GITHUB_TOKEN`; see adoption step 5.

```mermaid
flowchart LR
  opened[Issue opened or manual retry] --> gate
  gate{Decision label already set?} -- yes --> stop[Skip]
  gate -- no --> pending[Add needs-triage]
  pending --> agent[Claude reads the issue, recent issues and the repo]
  agent --> apply{Valid result?}
  apply -- yes --> done[One comment + outcome label, needs-triage removed]
  apply -- no --> failed[Needs-triage kept, run fails; Actions posts failure comment]
```

The agent job has read-only permissions and no shell, write, or network tools.
It returns a structured result, and [`scripts/issue-triage.py`](../scripts/issue-triage.py) validates it and makes every write.

- **Idempotent:** each issue has at most one triage comment, found by a hidden marker from a trusted login (`github-actions[bot]` by default, or comma-separated logins in `TRIAGE_MARKER_LOGINS`, matched case-insensitively) and updated in place.
  Runs for the same issue are serialised, and an issue that already has a decision label is skipped.
- **Human decisions win:** if a person sets a decision label before or during a run, nothing is overwritten.
  `apply` checks the same rules as `gate`, so a retried or repeated `apply` also leaves alone an issue that a person closed or whose outcome label they removed.
  Every write, in `gate` and `apply` alike, goes through one check that reads the issue again first and counts the run's own writes, so a person's close or decision label stops every write after it.
  The check and the write are two requests, so a change that lands between them is not seen.
  In the playbook format, leaving alone an issue whose outcome label a maintainer removed is the one behaviour change since the skill format was added: `apply` used to triage it again and restore the label.
  To re-triage, remove the decision label, add `needs-triage`, and run the workflow manually.
- **No false success:** a missing secret or label, agent failure, or invalid result leaves `needs-triage` and fails the run.
  In GitHub Actions, it posts a failure comment with the run link; local runners can set `TRIAGE_COMMENT_ON_FAILURE=0` to keep failure diagnostics in the local orchestrator instead of commenting on GitHub.
  When failure comments are disabled, the comment is written with `status=applying` until the outcome label is confirmed and then promoted to `status=done`; if the label write fails, the script attempts to roll back the comment, and if rollback also fails, the `status=applying` marker lets subsequent retries recognise and clean up or finish the incomplete write rather than treating it as a completed decision.
  Retry by re-running the failed jobs or running the workflow manually with the issue number.
  If a GitHub write itself fails, the run fails; a retry finishes a half-applied label change without overriding a different human decision.
  The skill format never finishes one: it leaves the issue for a person, as [Interrupted skill runs](#interrupted-skill-runs) describes.
- **Untrusted input:** issue text is redacted before it reaches the model and is passed as data, with older comments dropped past a size budget; agent text is redacted, stripped of HTML, images, and hidden markers, and has `@` mentions neutralised before posting.
- **No side effects:** in the default playbook format, triage never closes issues, opens issues or PRs, or edits code.
  The skill format below is the exception.

### Local T3 workflow runner

For owned repositories, local T3 Code workflows (`~/.t3/workflows/issue-triage.ts`) can drive [`scripts/issue-triage.py`](../scripts/issue-triage.py) directly instead of running GitHub Actions.
Each local run isolates the read-only investigator inside a clean `git archive` snapshot of the default branch (omitting `.git/` and ignored local secret files), passes `TRIAGE_MARKER_LOGINS` to include the maintainer login alongside `github-actions[bot]`, and sets `TRIAGE_COMMENT_ON_FAILURE=0` so failures pause inside T3 Workflows without posting failure comments to GitHub.
Do not enable both the GitHub Actions workflow and the local T3 workflow for the same repository.
The local workflow follows the `/triage` skill (`SKILL.md`, `AGENT-BRIEF.md`, `OUT-OF-SCOPE.md`) instead of the playbook, and passes `--format skill` to every command.
T3 keeps each step's result, so the investigator's result is kept only as `validate --format skill` prints it: checked as `apply` checks it, with every string redacted as it renders, or refused with the same fixed message.
Each kept string has every `\` and `&` that rendering would decode escaped once, so `apply` publishes from it exactly what it publishes from the raw result; a string that grows past its length limit that way is refused, as one written too long is.
Runs are titled with the repository and issue number, never the issue's title.

### Skill result format

`--format skill` (on `gate`, `context`, `validate`, `schema`, `apply`, and `check`; the default is `playbook`) swaps the result and its effects, and keeps the gate, marker, human-override, label-confirmation, and redaction behaviour above.
It never finishes a run that stopped partway; see [Interrupted skill runs](#interrupted-skill-runs).
The model returns plain fields that mirror the skill's templates, and the script renders every comment, record, and PR from them.
`schema --format skill` prints the result shape, with each field's length and list limits:

| Field | Value |
| --- | --- |
| `category` | `bug` or `enhancement` |
| `state` | `needs-info`, `ready-for-agent`, `ready-for-human`, or `wontfix` |
| `summary` | One line |
| `verified` | What the investigation checked by reading code, and what it could not check |
| `brief` | For `ready-for-agent` and `ready-for-human`: `current_behavior`, `desired_behavior`, `key_interfaces` (each a `name` and a `detail`), `acceptance_criteria`, `out_of_scope`, and `why_human` (`ready-for-human` only); otherwise `null` |
| `notes` | For `needs-info`: `established` and at least one of `questions`; otherwise `null` |
| `wontfix` | For `wontfix`: `reason` (`already-implemented`, `rejected-bug` with category `bug`, or `rejected-enhancement` with category `enhancement`), `explanation`, `implemented_in` (`already-implemented` only), and `record` (`rejected-enhancement` only: `concept`, `title`, `decision`, `reason`); otherwise `null` |

`apply` checks the result against that same schema, including unknown fields, plus the per-state rules, and fails with a message that names the field and never echoes its value.
Every string then goes through one publication escaper that ignores context, so each field renders as plain text.
Backslash escapes and character references are decoded and invisible characters removed, and that text is redacted; quotes or emphasis around a key, as in `**Password**: x`, still mark it as a credential.
The skill's AI disclaimer is dropped, whitespace joined to one line, and `!` before `[` removed so no image loads.
Every `&` and `<` is written as a character reference, so no HTML or marker survives, and every `@` is broken, so nobody is pinged.
Every other character GFM or GitHub's math reads inline (`` \ ` * _ ~ [ ] ( ) ! # | > $ ``), and the `:` of `://`, is escaped with a backslash.
So no emphasis, link, code span, or math can hide part of a field or join a secret's pieces, and the field renders as the text that was redacted.
URLs show in full but are not links; a bare `www.` URL that contains one of those characters still links and shows its backslash.
A field that starts a line or a list item also has a leading `-`, `+`, rule, setext underline, or ordered-list delimiter escaped, so it stays a paragraph.
Interface names sit in code spans, where nothing renders, so they get only the reference, `@`, and `\` escapes, and show those as written, such as `&lt;`, which is accepted.
Text that is empty once published is refused, and an interface name may not contain a backtick, written plainly or as a reference.
The comment is the skill's template with each field after its label or in a list item: an Agent Brief, an Agent Brief with why it needs a human, Triage Notes that name the reporter without pinging them, or the closing explanation with where an already-implemented feature lives; every comment ends with what was verified.

`gate --expect-out <file>` writes the issue as the gate left it: its decision, `needs-triage`, and category labels, its triage comment's id, status, and a SHA-256 digest of its body, its reopen count, and the newest comment id.
`context --expect-out <file>` writes that again from `TRIAGE_EXPECT` with only the newest comment id moved on to what the investigation saw, so a change after the gate is never taken as the baseline; without `TRIAGE_EXPECT` it writes the issue as it reads it.
`apply` takes that from `TRIAGE_EXPECT`, or reads its own when it starts, and checks it before every write: each branch, file, and PR write, the comment, each label, the close, and a failure's cleanup, counting only the writes it made itself.
When a label does not land, `apply` puts back the labels it changed before it, so a retry that reuses the expectation finds the issue as the investigation saw it.
The gate's own label changes check the issue as they first read it in the same way.
A close, a reopen, a changed decision, category, or `needs-triage` label, another triage comment, whether or not the issue had one, or an edit to the triage comment that keeps its marker stops the run with no further writes.
`apply` then does this, in order:

1. For `rejected-enhancement`, records the issue in `.out-of-scope/<concept>.md` through a PR from the branch `triage/out-of-scope-<issue>` to the default branch, and links the file and PR from the comment.
   The file is built here, never drafted by the model: a new concept gets a heading, the decision, the reason, and a `## Prior requests` list with this issue; an existing file is read from the default branch and gains one `- #<issue>: <title>` line under its last `## Prior requests` heading, with everything else kept.
   An issue the default branch already lists opens no PR.
   The branch is keyed to the issue, so a later investigation that names the concept differently reuses the same PR.
   An open or merged PR is reused as it is, and triage never commits to it.
   This issue's own run listed the issue before opening the PR, so an open PR whose record no longer lists it, or that deletes the record, was edited by a person: the triage fails and keeps `needs-triage`, making no write to the PR, its branch, or the issue's labels.
   Like any failed triage, it posts a failure comment unless `TRIAGE_COMMENT_ON_FAILURE=0`, which the local T3 workflow sets.
   A PR closed without merging means a person rejected the record: the triage fails, keeps `needs-triage`, and never writes to the branch.
   A branch that never got a PR is an interrupted run's, and is reused, gaining the record only if it lacks it, while its one change from the default branch is this record in commits this script made.
   Anything else on it fails the triage with `needs-triage` kept, and the branch is never rewritten.
   The PR body holds only the issue number, the path, and the published title, decision, and reason, with closing keywords broken, so merging it closes nothing.
   If this step fails, the issue keeps `needs-triage` with no comment, label, or close, and the error carries gh's message redacted, on one line, with workflow commands broken.
2. Posts the marker comment with `status=applying`: the hidden marker line, then the rendered template, with no footer.
   The marker is tagged `format=skill` and records `seen=<id>`, the newest comment id the investigation saw.
   An existing triage comment of either format is updated in place.
3. Adds the category label and removes the other one, then adds and confirms the state label.
4. Removes `needs-triage`, then, for `wontfix`, closes the issue as not planned.
5. Promotes the marker to `status=done`, the run's last write.

#### Interrupted skill runs

A run that stopped partway is never finished or resumed, since a person may have acted on the issue after it stopped.
`gate`, `apply`, and `check` treat an issue as interrupted when it has more than one triage comment, since a run keeps one, when its triage comment's marker says `status=applying`, or when a `format=skill` marker says `status=done` while the issue contradicts it: `needs-triage` is set beside a state label, other than by the gate's return to triage after the reporter replied, or the marker records `wontfix` and the open issue still has the `wontfix` label.
They then make no write, print `#<issue> was interrupted mid-triage; leaving it for a person`, and exit with status 3; `gate` also writes `run=false`.
`check` makes that test alone and only reads, so the sweep can list interrupted issues without starting a run for them; it exits 0 with no output for any other issue.
A run stopped between its close and its last write leaves a closed issue, which no run acts on; once reopened, it reads as interrupted.
To finish an interrupted issue, a person sets its labels and comment as they want them, or deletes the triage comment and adds `needs-triage` again for a fresh triage.
A run promotes its marker to `status=done` as its last write, so `needs-triage` beside a done marker with no state label is a person's request to triage again, not an interruption.
To re-triage a finished issue, a person removes its state label and adds `needs-triage`, and the next run updates the triage comment in place; deleting the triage comment and adding `needs-triage` also works.
The hidden `<!-- agent-triage ... -->` line at the top of the triage comment is what marks the issue as interrupted.
Keep that line when editing the comment: a comment without it, while `needs-triage` is set, is a reset, and the next run triages the issue afresh.

The skill format reads playbook markers as triage comments too: a playbook-triaged issue whose outcome label a person removed is left alone, and re-triage replaces the playbook comment in place.
`needs-info` returns to triage once the reporter replies, as the skill says.
When the issue author posts a comment newer than the marker's `seen` id, `gate` adds `needs-triage` and removes `needs-info`; a playbook marker, which records no `seen`, counts from its own id, and triage comments never count as replies.
`context` then carries the earlier notes as `prior_triage_note`, and `apply` updates that one comment in place with the new state.

The skill format adds two label roles, `bug` and `enhancement`, overridable with `TRIAGE_LABEL_BUG` and `TRIAGE_LABEL_ENHANCEMENT`.
It has no `duplicate` role, so a `duplicate` label never blocks it.
The local workflow reads a repository's `docs/agents/triage-labels.md` table from GitHub's default branch, when present, and passes each mapped role as a `TRIAGE_LABEL_<ROLE>` override.
T3 workflows have no issue-comment trigger, so the `issue-triage-sweep` workflow runs daily at 06:00 server time, and can be started by hand, to pick up reporter replies.
It searches each repository's open issues by label, paging through up to 1,000 per search: every issue without `ready-for-agent` or `ready-for-human`, and every issue still labelled `needs-triage`.
It starts one triage run per issue per sweep, keyed to the sweep's run and the issue, so a retried sweep starts no second run and the next sweep retries an issue whose run failed; the gate decides what each one needs.
It first runs `check` on each issue, lists the interrupted ones in its result as `<repo>#<issue>`, and starts no run for them.
A repository whose issues cannot be read is listed in the result with the error, and the sweep goes on to the next repository.
Each `apply` logs one line with the summary collapsed and any workflow command neutralised; the playbook format's line is unchanged.

Duplicate detection compares the 300 most recent issues; older duplicates need a person.
An issue with more than 3,000 comments fails the gate with a message asking for manual triage.

## Adopting in a repository

1. Copy the issue forms and PR templates into `.github/` only where the repository has none of that kind.
   If it already has templates, compare fields and add missing ones by hand; never overwrite.
   Replace generic wording with repository specifics such as support links, environment fields, and areas.
2. Copy `templates/github/workflows/issue-triage.yml` to `.github/workflows/issue-triage.yml`.
   Pin the `uses:` ref and `agent-scripts-ref` to the same reviewed commit SHA, and set label inputs if the approved names differ.
   The repository is `Artic0din/devkit`; `agent-scripts-ref` remains the public input name for compatibility.
3. Make `CLAUDE_CODE_OAUTH_TOKEN` available as a repository or organisation secret.
4. Create the role labels before enabling the workflow, or run the #25 label sync.
   GitHub silently ignores a label the repository lacks, so the workflow re-reads the issue and fails the run when a label did not apply.
5. GitHub starts no workflow for an issue created with a workflow's own `GITHUB_TOKEN`.
   A workflow that creates issues that way must also run `gh workflow run issue-triage.yml -R "$GITHUB_REPOSITORY" -f issue-number=<n>`, which needs `actions: write`; dispatch events are exempt from that rule.
6. Open a test issue and confirm the outcome label and single comment appear.

Global instructions only reach agents.
Browser forms need the repository's own templates, and triage of browser and API submissions needs the workflow.

## Validation

`python3 scripts/test-issue-triage.py` covers gating, outcomes, retries, interrupted label changes, repeated delivery, human overrides, label overrides, duplicates, malformed results, redaction, and context building offline.
It covers the skill format the same way, including a run stopped after every write, with or without a person's change after it, a person's change before every write of every path, out-of-scope records and PRs, reporter replies, the publication escaper, and every invalid field.
It runs on Python 3.9, the macOS system Python, and later.
