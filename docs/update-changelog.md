---
summary: 'DevKit generates CHANGELOG.md automatically; manual curation checklist for repositories without that automation'
read_when:
  - Updating CHANGELOG.md or drafting release notes.
---
# Update CHANGELOG.md

DevKit generates `CHANGELOG.md` automatically through `.github/workflows/release.yml`.
Do not edit `CHANGELOG.md` by hand in DevKit pull requests.
Write the pull request's `## Release Notes` section instead, as [RELEASING.md](RELEASING.md) describes.

The checklist below is only for repositories without automated changelog generation.
Use it to curate user-facing changes since the last release tag into their `CHANGELOG.md`.

## Scope & Inputs
- Read the repo's `AGENTS.MD` first, and its release doc if it has one.
- Baseline version: use the provided baseline; otherwise the latest tag from `git describe --tags --abbrev=0`.
- Target file: the repo's `CHANGELOG.md`, kept specific to that project.

## Steps
1) **Pick baseline**
   - If none given: `git describe --tags --abbrev=0` → `<tag>`.
2) **Collect commits since baseline**
   ```bash
   git log <tag>..HEAD --oneline --reverse
   ```
   Skim the diff as needed to understand user-visible impact.
3) **Curate entries (user-facing only)**
   - Include: shipped features, fixes, breaking changes, notable UX or behavior tweaks.
   - Exclude: internal refactors, typo-only edits, dependency bumps without user impact, features added then removed in the same window.
   - Order by impact: breaking → features → fixes → misc.
   - Add PR/issue numbers when available (`#123`); if you work commit-only, skip the reference and keep the bullet concise (avoid raw hashes).
4) **Edit `CHANGELOG.md`**
   - Ensure there is an `## [Unreleased]` section at the top; create it if missing.
   - Append bullets under `[Unreleased]`; keep existing style (bullets, past-tense verbs or short descriptors, code in backticks).
   - When tagging a release, move the curated notes from `[Unreleased]` into the new version's section.
5) **Sanity checks**
   - Markdown renders; no duplicate entries; wording concise.
   - After a release ships, start a fresh `[Unreleased]` section for the next one.

## Quick format example
```markdown
## [Unreleased]
- Added configurable status probe refresh interval. #123
- Fixed menu bar icon dimming on sleep/wake. #128
```
