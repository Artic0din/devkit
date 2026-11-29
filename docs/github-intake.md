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
  To re-triage, remove the decision label, add `needs-triage`, and run the workflow manually.
- **No false success:** a missing secret or label, agent failure, or invalid result leaves `needs-triage` and fails the run.
  In GitHub Actions, it posts a failure comment with the run link; local runners can set `TRIAGE_COMMENT_ON_FAILURE=0` to keep failure diagnostics in the local orchestrator instead of commenting on GitHub.
  When failure comments are disabled, the comment is written with `status=applying` until the outcome label is confirmed and then promoted to `status=done`; if the label write fails, the script attempts to roll back the comment, and if rollback also fails, the `status=applying` marker lets subsequent retries recognise and clean up or finish the incomplete write rather than treating it as a completed decision.
  Retry by re-running the failed jobs or running the workflow manually with the issue number.
  If a GitHub write itself fails, the run fails; a retry finishes a half-applied label change without overriding a different human decision.
- **Untrusted input:** issue text is redacted before it reaches the model and is passed as data, with older comments dropped past a size budget; agent text is redacted, stripped of HTML, images, and hidden markers, and has `@` mentions neutralised before posting.
- **No side effects:** in the default playbook format, triage never closes issues, opens issues or PRs, or edits code.
  The skill format below is the exception.

### Local T3 workflow runner

For owned repositories, local T3 Code workflows (`~/.t3/workflows/issue-triage.ts`) can drive [`scripts/issue-triage.py`](../scripts/issue-triage.py) directly instead of running GitHub Actions.
Each local run isolates the read-only investigator inside a clean `git archive` snapshot of the default branch (omitting `.git/` and ignored local secret files), passes `TRIAGE_MARKER_LOGINS` to include the maintainer login alongside `github-actions[bot]`, and sets `TRIAGE_COMMENT_ON_FAILURE=0` so failures pause inside T3 Workflows without posting failure comments to GitHub.
Do not enable both the GitHub Actions workflow and the local T3 workflow for the same repository.
The local workflow follows the `/triage` skill (`SKILL.md`, `AGENT-BRIEF.md`, `OUT-OF-SCOPE.md`) instead of the playbook, and passes `--format skill` to every command.

### Skill result format

`--format skill` (on `gate`, `context`, `schema`, and `apply`; the default is `playbook`) swaps the result and its effects, and keeps the gate, marker, retry, human-override, label-confirmation, and redaction behaviour above.
`schema --format skill` prints the result shape:

| Field | Value |
| --- | --- |
| `category` | `bug` or `enhancement` |
| `state` | `needs-info`, `ready-for-agent`, `ready-for-human`, or `wontfix` |
| `wontfix_reason` | `null`, or for `wontfix` only: `already-implemented`, `rejected-bug` (category `bug`), or `rejected-enhancement` (category `enhancement`) |
| `summary` | One line for logs |
| `comment` | The full comment in the skill's format: agent brief, triage notes, or closing explanation |
| `out_of_scope` | `null`, or for `rejected-enhancement` only: `concept` (a kebab-case slug) and `content` (the whole `.out-of-scope/<concept>.md` file) |

`apply` rejects any other combination with a specific error, and leaves `needs-triage` in place.
Before publishing, it drops the skill's AI disclaimer line from the summary, comment, and record, and refuses text that is empty once markup and invisible characters are removed.
It then does this, in order:

1. For `rejected-enhancement`, opens a PR on the default branch that adds or updates `.out-of-scope/<concept>.md`, from the branch `triage/out-of-scope-<issue>`, and links the file and PR from the comment.
   The branch is keyed to the issue, so a later investigation that names the concept differently reuses the same PR.
   An open or merged PR for the branch is reused as it is, and the comment links the record it proposes.
   A PR closed without merging means a person rejected the record: the triage fails, keeps `needs-triage`, and never writes to the branch.
   A leftover branch that never got a PR is reset to the default branch first.
   The record is redacted, has images removed, and has HTML escaped outside code fences and inline code; a concept slug the redactor would change is refused.
   The PR body holds only the issue number, the path, and the sanitised summary, with closing keywords broken, so merging it closes nothing.
   Before and after this step, a person's close or new state label stops the run.
   If this step fails, the issue keeps `needs-triage` with no comment, label, or close.
2. Posts the marker comment: the hidden marker line, tagged `format=skill`, then the sanitised `comment`, with no footer.
3. Adds the category label and removes the other one, then adds and confirms the state label.
4. Removes `needs-triage`, then, for `wontfix`, closes the issue as not planned.
   The close re-reads the issue first, and refuses with an error when another state label appeared during the run.
   A retry closes any open issue whose skill-format marker records `wontfix` and whose only state label is `wontfix`, unless a person reopened it, so a close that failed is finished however the run stopped.
   Only the `format=skill` tag lets recovery close an issue; a playbook marker never does.

`needs-info` returns to triage once the reporter replies, as the skill says.
When the issue author comments after the skill-format triage notes were last written, `gate` adds `needs-triage` and removes `needs-info`.
`context` then carries the earlier notes as `prior_triage_note`, and `apply` updates that one comment in place with the new state.

The skill format adds two label roles, `bug` and `enhancement`, overridable with `TRIAGE_LABEL_BUG` and `TRIAGE_LABEL_ENHANCEMENT`.
It has no `duplicate` role, so a `duplicate` label never blocks it.
The local workflow reads a repository's `docs/agents/triage-labels.md` table from GitHub's default branch, when present, and passes each mapped role as a `TRIAGE_LABEL_<ROLE>` override.
T3 workflows have no issue-comment trigger, so the `issue-triage-sweep` workflow is what picks up reporter replies: besides untriaged issues, it starts a run for a `needs-info` issue whose reporter commented after the triage notes, and for an open `wontfix` issue, whose close the gate finishes if it never landed.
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
It covers the skill format the same way, including closes interrupted at every write, out-of-scope PRs, reporter replies, publication safeguards, and every invalid field combination.
It runs on Python 3.9, the macOS system Python, and later.
