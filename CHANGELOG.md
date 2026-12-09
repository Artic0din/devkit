# Changelog

All notable changes to this project are documented in this file.

## [Unreleased]

<!-- changelog:releases -->

## [0.30.2] - 2026-12-09

### Fixes

- **T3 Settings Sync**: Soft-exit when fleet peers are offline ([#175](https://github.com/Artic0din/devkit/pull/175), [`4e7954d8`](https://github.com/Artic0din/devkit/commit/4e7954d8))

### Documentation

- **Agents**: Update AGENTS.MD for cross-OS paths and T3 fleet names ([#173](https://github.com/Artic0din/devkit/pull/173), [`5e1dbdb4`](https://github.com/Artic0din/devkit/commit/5e1dbdb4))

## [0.30.1] - 2026-12-08

### Fixes

- **Workflows**: Bound morning-pr-ci-sweep GraphQL page size and retry transient errors ([#172](https://github.com/Artic0din/devkit/pull/172), [`01368a61`](https://github.com/Artic0din/devkit/commit/01368a61))

## [0.30.0] - 2026-12-08

### Features

- **Guardrails**: Add Claude Bash scrub hook, deferred host guard, baseline secret scan, and manifest pruning ([#168](https://github.com/Artic0din/devkit/pull/168), [`dc314b57`](https://github.com/Artic0din/devkit/commit/dc314b57))

## [0.29.0] - 2026-12-08

### Features

- **Workflows**: Add deterministic sweep workflows, Linux portability, and test-all ([#166](https://github.com/Artic0din/devkit/pull/166), [`0b3b938e`](https://github.com/Artic0din/devkit/commit/0b3b938e))

## [0.28.0] - 2026-12-08

### Features

- **Fleet Sync**: Add declarative cross-OS fleet sync and verification harness ([#164](https://github.com/Artic0din/devkit/pull/164), [`8f8d04af`](https://github.com/Artic0din/devkit/commit/8f8d04af))

## [0.27.1] - 2026-12-07

### Fixes

- **T3 Settings Sync**: Translate provider HOME paths and keep secret flags local ([#163](https://github.com/Artic0din/devkit/pull/163), [`4a6919ae`](https://github.com/Artic0din/devkit/commit/4a6919ae))

## [0.27.0] - 2026-12-07

### Features

- **T3 Settings Sync**: Add docker-box Linux host, systemd units, and local path/icon exclusions ([#162](https://github.com/Artic0din/devkit/pull/162), [`e6309bbf`](https://github.com/Artic0din/devkit/commit/e6309bbf))

## [0.26.2] - 2026-12-07

### Fixes

- **T3 Settings Sync**: Keep environmentName local to each workstation ([#161](https://github.com/Artic0din/devkit/pull/161), [`eaa88fc1`](https://github.com/Artic0din/devkit/commit/eaa88fc1))

## [0.26.1] - 2026-12-07

### Fixes

- **Agent Sweep**: Unify pure verdict engine and close safety gaps ([#160](https://github.com/Artic0din/devkit/pull/160), [`8faa76b7`](https://github.com/Artic0din/devkit/commit/8faa76b7))

## [0.26.0] - 2026-12-07

### Features

- **Pull Requests**: Enforce hands-off babysit-pr merge and closeout ([#159](https://github.com/Artic0din/devkit/pull/159), [`aba72e53`](https://github.com/Artic0din/devkit/commit/aba72e53))

### Documentation

- **Autoreview**: Tighten kodus auth timeout and note worktree diff export ([#157](https://github.com/Artic0din/devkit/pull/157), [`ad4b62d8`](https://github.com/Artic0din/devkit/commit/ad4b62d8))
- **Agents**: Prune rationale prose and disclose branch-only rules ([#158](https://github.com/Artic0din/devkit/pull/158), [`04e4c867`](https://github.com/Artic0din/devkit/commit/04e4c867))

## [0.25.0] - 2026-12-06

### Features

- **Agent Sweep**: Clear idle clones, stale DerivedData and old scratch ([#155](https://github.com/Artic0din/devkit/pull/155), [`59efcaab`](https://github.com/Artic0din/devkit/commit/59efcaab))

## [0.24.1] - 2026-12-06

### Fixes

- **Agent Sweep**: Keep finished worktrees only for secret-like files ([#154](https://github.com/Artic0din/devkit/pull/154), [`3d06a834`](https://github.com/Artic0din/devkit/commit/3d06a834))

## [0.24.0] - 2026-12-06

### Features

- **T3 Settings Sync**: Sync every setting both ways, newest change wins ([#156](https://github.com/Artic0din/devkit/pull/156), [`74ae9481`](https://github.com/Artic0din/devkit/commit/74ae9481))

### Documentation

- **Agents**: Move Kodus specifics out of AGENTS.md ([#153](https://github.com/Artic0din/devkit/pull/153), [`6f15dca3`](https://github.com/Artic0din/devkit/commit/6f15dca3))

## [0.23.1] - 2026-12-06

### Fixes

- **Hooks**: Make agents name a fleet host for new T3 threads ([#151](https://github.com/Artic0din/devkit/pull/151), [`e6ee484e`](https://github.com/Artic0din/devkit/commit/e6ee484e))

### Refactors & Maintenance

- **GitHub**: Remove vendored Copilot instructions and agents ([#147](https://github.com/Artic0din/devkit/pull/147), [`f43b62ee`](https://github.com/Artic0din/devkit/commit/f43b62ee))

### Tests

- **Hooks**: Guard whitespace runs in quoted secret field names ([#146](https://github.com/Artic0din/devkit/pull/146), [`a7370169`](https://github.com/Artic0din/devkit/commit/a7370169))

### Documentation

- **Agents**: Prune rules that checks enforce or no run needed ([#148](https://github.com/Artic0din/devkit/pull/148), [`65e9d1f7`](https://github.com/Artic0din/devkit/commit/65e9d1f7))
- **Agents**: Make i-have-adhd output rules always on ([#150](https://github.com/Artic0din/devkit/pull/150), [`09f755dc`](https://github.com/Artic0din/devkit/commit/09f755dc))

### CI

- **Baseline**: Fail draft PRs and closing keywords in commits ([#144](https://github.com/Artic0din/devkit/pull/144), [`680acf3a`](https://github.com/Artic0din/devkit/commit/680acf3a))
- **Checks**: Block hand-edited changelogs and cap AGENTS.MD ([#145](https://github.com/Artic0din/devkit/pull/145), [`68b5301a`](https://github.com/Artic0din/devkit/commit/68b5301a))

## [0.23.0] - 2026-12-05

### Features

- **Scripts**: Upload PR and issue media with the gh token ([#143](https://github.com/Artic0din/devkit/pull/143), [`401d75ff`](https://github.com/Artic0din/devkit/commit/401d75ff))

### Documentation

- **Agents**: Scope review-fix rules and require resolving every thread ([`943d5310`](https://github.com/Artic0din/devkit/commit/943d5310))
- **Review**: Limit review fixes to PR scope and rate every finding ([#139](https://github.com/Artic0din/devkit/pull/139), [`e4ee70a4`](https://github.com/Artic0din/devkit/commit/e4ee70a4))
- **Agents**: Keep PRs small and reference their tasks ([#140](https://github.com/Artic0din/devkit/pull/140), [`60cd2b61`](https://github.com/Artic0din/devkit/commit/60cd2b61))
- **Agents**: Spread T3 Code subagents across the fleet ([#141](https://github.com/Artic0din/devkit/pull/141), [`803fa8d2`](https://github.com/Artic0din/devkit/commit/803fa8d2))
- **Agents**: Correct T3 Code rules against T3 source ([#142](https://github.com/Artic0din/devkit/pull/142), [`b04c6fc5`](https://github.com/Artic0din/devkit/commit/b04c6fc5))

## [0.22.0] - 2026-11-29

### Features

- **Triage**: Apply /triage skill results with --format skill ([#138](https://github.com/Artic0din/devkit/pull/138), [`fe187c96`](https://github.com/Artic0din/devkit/commit/fe187c96))

## [0.21.1] - 2026-11-29

### Fixes

- **Hooks**: Redact escaped, spaced and call-tail secret fields ([#134](https://github.com/Artic0din/devkit/pull/134), [`3b6c8683`](https://github.com/Artic0din/devkit/commit/3b6c8683))

## [0.21.0] - 2026-11-29

### Features

- **Workflows**: Add the ready-for-agent issue worker ([#135](https://github.com/Artic0din/devkit/pull/135), [`d6e6304f`](https://github.com/Artic0din/devkit/commit/d6e6304f))

## [0.20.0] - 2026-11-29

### Features

- **Workflows**: Add config-driven T3 Code workflows and installer ([#129](https://github.com/Artic0din/devkit/pull/129), [`908cc5bc`](https://github.com/Artic0din/devkit/commit/908cc5bc))

## [0.19.0] - 2026-11-29

### Features

- **Triage**: Support local workflow runners in issue-triage.py ([#130](https://github.com/Artic0din/devkit/pull/130), [`6075136d`](https://github.com/Artic0din/devkit/commit/6075136d))

## [0.18.1] - 2026-11-29

### Performance

- **Context**: Cut always-loaded instructions in this repo ([#126](https://github.com/Artic0din/devkit/pull/126), [`260c4d8e`](https://github.com/Artic0din/devkit/commit/260c4d8e))

### Documentation

- **Agents**: Remove contradictions, duplicates and stale docs ([#127](https://github.com/Artic0din/devkit/pull/127), [`7bdd2036`](https://github.com/Artic0din/devkit/commit/7bdd2036))

## [0.18.0] - 2026-11-29

### Features

- **Releases**: Adopt automated changelog and release workflow ([#125](https://github.com/Artic0din/devkit/pull/125), [`7d824136`](https://github.com/Artic0din/devkit/commit/7d824136))

## [0.17.0] - 2026-11-29

### Features

- **Fleet**: Verify native catalogs and selected composer skills ([#115](https://github.com/Artic0din/devkit/pull/115), [`0c06a1ad`](https://github.com/Artic0din/devkit/commit/0c06a1ad))
- **Fleet**: Check recovery material and the first cleanup host ([#114](https://github.com/Artic0din/devkit/pull/114), [`16f1f3e9`](https://github.com/Artic0din/devkit/commit/16f1f3e9))
- **Pull Requests**: Verify the published head before replying ([#113](https://github.com/Artic0din/devkit/pull/113), [`e7216317`](https://github.com/Artic0din/devkit/commit/e7216317))
- **Storage**: Reclaim task-owned build resources ([#120](https://github.com/Artic0din/devkit/pull/120), [`25e0bfcb`](https://github.com/Artic0din/devkit/commit/25e0bfcb))
- **Fleet**: Sync T3 pstack models, project overrides, and skew ([#123](https://github.com/Artic0din/devkit/pull/123), [`735d70ad`](https://github.com/Artic0din/devkit/commit/735d70ad))

### Fixes

- **Fleet**: Sync T3 registry provider registrations ([#105](https://github.com/Artic0din/devkit/pull/105), [`cdda824b`](https://github.com/Artic0din/devkit/commit/cdda824b))
- **Sweep**: Align worktree retention and T3 activity checks ([#122](https://github.com/Artic0din/devkit/pull/122), [`f93d1632`](https://github.com/Artic0din/devkit/commit/f93d1632))

### Tests

- **Hooks**: Freeze published output filter behavior ([#111](https://github.com/Artic0din/devkit/pull/111), [`8b99f265`](https://github.com/Artic0din/devkit/commit/8b99f265))

### Documentation

- **Fleet**: Record decisions on the existing board ([#112](https://github.com/Artic0din/devkit/pull/112), [`41592ac3`](https://github.com/Artic0din/devkit/commit/41592ac3))
- **Agents**: Restrict ELI5 summaries to pull requests only ([#116](https://github.com/Artic0din/devkit/pull/116), [`c968914a`](https://github.com/Artic0din/devkit/commit/c968914a))
- **Operations**: Document T3 Code orchestration and watch defaults ([#117](https://github.com/Artic0din/devkit/pull/117), [`10511c95`](https://github.com/Artic0din/devkit/commit/10511c95))
- **Agents**: Name attribution banners in the agent-attribution ban ([#118](https://github.com/Artic0din/devkit/pull/118), [`4df03d40`](https://github.com/Artic0din/devkit/commit/4df03d40))
- **Agents**: Trim duplicate rules from AGENTS.MD ([#119](https://github.com/Artic0din/devkit/pull/119), [`7914b5ab`](https://github.com/Artic0din/devkit/commit/7914b5ab))
- **Operations**: Expand T3 orchestration, context, and PR link rules ([#121](https://github.com/Artic0din/devkit/pull/121), [`cd1026a2`](https://github.com/Artic0din/devkit/commit/cd1026a2))
- **README**: Redesign README with rule-link hero and layer diagram ([#124](https://github.com/Artic0din/devkit/pull/124), [`762dae9f`](https://github.com/Artic0din/devkit/commit/762dae9f))

## [0.16.0] - 2026-11-24

### Features

- **Scripts**: Keep T3 Code settings the same on every fleet Mac ([#95](https://github.com/Artic0din/devkit/pull/95), [`f4b82ef5`](https://github.com/Artic0din/devkit/commit/f4b82ef5))
- **CI**: Check PR titles, commits, attribution and paths in baseline ([#97](https://github.com/Artic0din/devkit/pull/97), [`1131378c`](https://github.com/Artic0din/devkit/commit/1131378c))

### Fixes

- **Sweep**: Make the merged-worktree test pass on Git before 2.56 ([#94](https://github.com/Artic0din/devkit/pull/94), [`4259eb4c`](https://github.com/Artic0din/devkit/commit/4259eb4c))
- **Skills**: Stop vendored PR skills from adding agent attribution ([#96](https://github.com/Artic0din/devkit/pull/96), [`4752e988`](https://github.com/Artic0din/devkit/commit/4752e988))
- **CI**: Authorize automatic local quota fallback ([#99](https://github.com/Artic0din/devkit/pull/99), [`e78bda94`](https://github.com/Artic0din/devkit/commit/e78bda94))

### Refactors & Maintenance

- **Skills**: Update tstack to 11e37a7 ([#98](https://github.com/Artic0din/devkit/pull/98), [`4e1604ab`](https://github.com/Artic0din/devkit/commit/4e1604ab))
- **Skills**: Remove global skills and MCP templates ([#100](https://github.com/Artic0din/devkit/pull/100), [`b9bbe056`](https://github.com/Artic0din/devkit/commit/b9bbe056))

### Documentation

- **Agents**: Drop the Codex overlay ([#101](https://github.com/Artic0din/devkit/pull/101), [`3b96f441`](https://github.com/Artic0din/devkit/commit/3b96f441))
- **Agents**: Limit changelog entries to user-visible changes ([#102](https://github.com/Artic0din/devkit/pull/102), [`fa5fcfa3`](https://github.com/Artic0din/devkit/commit/fa5fcfa3))
- **Agents**: Require automatic CI quota fallback ([#104](https://github.com/Artic0din/devkit/pull/104), [`69a591cf`](https://github.com/Artic0din/devkit/commit/69a591cf))
- **Agents**: Name the merge tool's SHA and surface the zsh rule ([#103](https://github.com/Artic0din/devkit/pull/103), [`fce0db65`](https://github.com/Artic0din/devkit/commit/fce0db65))

## [0.15.0] - 2026-11-13

### Features

- **Scripts**: Add agent-sweep to report and remove agent leftovers ([#81](https://github.com/Artic0din/devkit/pull/81), [`eddbcf78`](https://github.com/Artic0din/devkit/commit/eddbcf78))
- **Fleet**: Run agent-sweep daily on every Mac ([#83](https://github.com/Artic0din/devkit/pull/83), [`812bc962`](https://github.com/Artic0din/devkit/commit/812bc962))
- **Sweep**: Remove worktrees idle for 14 days, work included ([#84](https://github.com/Artic0din/devkit/pull/84), [`3346e6e5`](https://github.com/Artic0din/devkit/commit/3346e6e5))
- **Fleet**: Keep every agent's worktrees and scratch in one place ([#85](https://github.com/Artic0din/devkit/pull/85), [`af8ffb6c`](https://github.com/Artic0din/devkit/commit/af8ffb6c))
- **Skills**: Add a page listing each skill's source and version ([#71](https://github.com/Artic0din/devkit/pull/71), [`28fa43fe`](https://github.com/Artic0din/devkit/commit/28fa43fe))
- **Skills**: Add Google Chrome web guidance skills with telemetry off ([#72](https://github.com/Artic0din/devkit/pull/72), [`0cb6ca53`](https://github.com/Artic0din/devkit/commit/0cb6ca53))
- **Workflows**: Preserve local build and session triage tools ([#19](https://github.com/Artic0din/devkit/pull/19), [`79483bf2`](https://github.com/Artic0din/devkit/commit/79483bf2))
- **Sweep**: Remove finished worktrees at once, others after 5 days ([#87](https://github.com/Artic0din/devkit/pull/87), [`aec04a87`](https://github.com/Artic0din/devkit/commit/aec04a87))
- **Browser**: Add isolated Obscura agent browsing ([`031c5970`](https://github.com/Artic0din/devkit/commit/031c5970))

### Fixes

- **Hooks**: Accept combined string Bash output in Codex scrub hook ([#73](https://github.com/Artic0din/devkit/pull/73), [`40be8240`](https://github.com/Artic0din/devkit/commit/40be8240))
- **Sweep**: Run removals from the main checkout ([#86](https://github.com/Artic0din/devkit/pull/86), [`492ee247`](https://github.com/Artic0din/devkit/commit/492ee247))
- **Cursor**: Give Cursor agents the full AGENTS.MD text ([#89](https://github.com/Artic0din/devkit/pull/89), [`715c99cc`](https://github.com/Artic0din/devkit/commit/715c99cc))

### Refactors & Maintenance

- **Skills**: Update tstack so council fixes known issues first ([#76](https://github.com/Artic0din/devkit/pull/76), [`1e4ebe5a`](https://github.com/Artic0din/devkit/commit/1e4ebe5a))
- **Skills**: Preserve reviewed local Copilot library ([#24](https://github.com/Artic0din/devkit/pull/24), [`05ba57d9`](https://github.com/Artic0din/devkit/commit/05ba57d9))
- **Skills**: Update third-party skills to current upstream ([#88](https://github.com/Artic0din/devkit/pull/88), [`66a5e984`](https://github.com/Artic0din/devkit/commit/66a5e984))
- **Security**: Remove gitleaks ([#92](https://github.com/Artic0din/devkit/pull/92), [`6597dc2e`](https://github.com/Artic0din/devkit/commit/6597dc2e))

### Documentation

- **Agents**: End PRs with an ELI5 and ban agent attribution ([#77](https://github.com/Artic0din/devkit/pull/77), [`146ac86b`](https://github.com/Artic0din/devkit/commit/146ac86b))
- **Agents**: Stop agents leaving worktrees, installs and simulators behind ([#82](https://github.com/Artic0din/devkit/pull/82), [`8f0879d0`](https://github.com/Artic0din/devkit/commit/8f0879d0))
- **Agents**: Apply Ryan's AGENTS.MD edits ([#91](https://github.com/Artic0din/devkit/pull/91), [`bb3a2ac0`](https://github.com/Artic0din/devkit/commit/bb3a2ac0))
- **Tools**: Replace RepoBar with CodexBar and gh ([#90](https://github.com/Artic0din/devkit/pull/90), [`8aa646eb`](https://github.com/Artic0din/devkit/commit/8aa646eb))

## [0.14.0] - 2026-10-28

### Features

- **Skills**: Add /cos Chief of Staff skill ([#53](https://github.com/Artic0din/devkit/pull/53), [`0d317df6`](https://github.com/Artic0din/devkit/commit/0d317df6))
- **Skills**: Add video-analysis visual brief skill ([#58](https://github.com/Artic0din/devkit/pull/58), [`ab71188a`](https://github.com/Artic0din/devkit/commit/ab71188a))
- **Skills**: Vendor tstack PR-workflow skills ([#65](https://github.com/Artic0din/devkit/pull/65), [`650870b4`](https://github.com/Artic0din/devkit/commit/650870b4))
- **Skills**: Preserve validated PR walkthrough ([#23](https://github.com/Artic0din/devkit/pull/23), [`3f28c8ad`](https://github.com/Artic0din/devkit/commit/3f28c8ad))

### Fixes

- **GitHub**: Pass a numeric issue number on triage dispatch ([#41](https://github.com/Artic0din/devkit/pull/41), [`cadf0062`](https://github.com/Artic0din/devkit/commit/cadf0062))
- **CI**: Reject baseline paths outside the caller checkout ([#52](https://github.com/Artic0din/devkit/pull/52), [`546c21be`](https://github.com/Artic0din/devkit/commit/546c21be))
- **Hooks**: Publish safe staged-secret checks ([`125411c4`](https://github.com/Artic0din/devkit/commit/125411c4))
- **Skills**: Preserve canonical aliases during sync ([#15](https://github.com/Artic0din/devkit/pull/15), [`90fb345f`](https://github.com/Artic0din/devkit/commit/90fb345f))
- **Hooks**: Publish bounded Codex output filtering ([#18](https://github.com/Artic0din/devkit/pull/18), [`91a5400a`](https://github.com/Artic0din/devkit/commit/91a5400a))

### Refactors & Maintenance

- **Repository**: Finish DevKit identity references ([#48](https://github.com/Artic0din/devkit/pull/48), [`dc4e48b8`](https://github.com/Artic0din/devkit/commit/dc4e48b8))
- **Skills**: Remove the CoS workflow ([#55](https://github.com/Artic0din/devkit/pull/55), [`9f95e8aa`](https://github.com/Artic0din/devkit/commit/9f95e8aa))
- **Hooks**: Remove agent host pre-commit-secrets hooks ([#67](https://github.com/Artic0din/devkit/pull/67), [`69766548`](https://github.com/Artic0din/devkit/commit/69766548))
- **Skills**: Remove gstack-retro and Gstack setup notes ([#66](https://github.com/Artic0din/devkit/pull/66), [`741860f6`](https://github.com/Artic0din/devkit/commit/741860f6))
- **Nas**: Migrate runtime skill to Dockhand ([#56](https://github.com/Artic0din/devkit/pull/56), [`10ef1484`](https://github.com/Artic0din/devkit/commit/10ef1484))
- **Skills**: Preserve installed browser and discovery sources ([#21](https://github.com/Artic0din/devkit/pull/21), [`ee124775`](https://github.com/Artic0din/devkit/commit/ee124775))

### Documentation

- **Agents**: Exempt local-only memory repositories ([#54](https://github.com/Artic0din/devkit/pull/54), [`38d98888`](https://github.com/Artic0din/devkit/commit/38d98888))
- **Configuration**: Publish existing Metisary activation ([#16](https://github.com/Artic0din/devkit/pull/16), [`f88f5f21`](https://github.com/Artic0din/devkit/commit/f88f5f21))
- **Fleet**: Reach the iMac by name and list the joining Mac mini and Windows PC ([#68](https://github.com/Artic0din/devkit/pull/68), [`0159f4c6`](https://github.com/Artic0din/devkit/commit/0159f4c6))
- **Agents**: Remove Basic Memory references ([#61](https://github.com/Artic0din/devkit/pull/61), [`c5685028`](https://github.com/Artic0din/devkit/commit/c5685028))
- **Agents**: Add UX/DX/AX and screen copy rules ([#63](https://github.com/Artic0din/devkit/pull/63), [`d3e43cd3`](https://github.com/Artic0din/devkit/commit/d3e43cd3))
- **Agents**: Require live checks for setup and failure questions ([#64](https://github.com/Artic0din/devkit/pull/64), [`ebad63fb`](https://github.com/Artic0din/devkit/commit/ebad63fb))

### CI

- **Workflows**: Consolidate the repository baseline into DevKit ([#50](https://github.com/Artic0din/devkit/pull/50), [`21fc5818`](https://github.com/Artic0din/devkit/commit/21fc5818))

## [0.13.0] - 2026-09-27

### Features

- **Rules**: Adopt the global rules file as AGENTS.MD ([`6d588787`](https://github.com/Artic0din/devkit/commit/6d588787))
- **GitHub**: Add default intake templates and issue triage ([#28](https://github.com/Artic0din/devkit/pull/28), [`54beb0f0`](https://github.com/Artic0din/devkit/commit/54beb0f0))

### Fixes

- **Skills**: Update and separate retrospective commands ([#13](https://github.com/Artic0din/devkit/pull/13), [`e1abb8a8`](https://github.com/Artic0din/devkit/commit/e1abb8a8))

### Refactors & Maintenance

- pr474 b64 chunks 0-3 ([`353c2d43`](https://github.com/Artic0din/devkit/commit/353c2d43))
- Ensure full md path ([`86188d9d`](https://github.com/Artic0din/devkit/commit/86188d9d))
- Restore pr474-repo-assist-full.md ([`505ce4fe`](https://github.com/Artic0din/devkit/commit/505ce4fe))
- **Skills**: Adapt the fork to Ryan's environment ([`64223d15`](https://github.com/Artic0din/devkit/commit/64223d15))
- **Skills**: Drop the last 1Password routes ([#4](https://github.com/Artic0din/devkit/pull/4), [`47a406fb`](https://github.com/Artic0din/devkit/commit/47a406fb))
- Adopt the rebuilt environment layout ([`588a6842`](https://github.com/Artic0din/devkit/commit/588a6842))
- **Hooks**: Remove dangerous Git blocker defaults ([#12](https://github.com/Artic0din/devkit/pull/12), [`f547727e`](https://github.com/Artic0din/devkit/commit/f547727e))
- **Skills**: Curate portable Pstack writing and verification ([#14](https://github.com/Artic0din/devkit/pull/14), [`de5bb484`](https://github.com/Artic0din/devkit/commit/de5bb484))

### Tests

- **Fleet**: Assert the validate output contract ([`5c9d0fac`](https://github.com/Artic0din/devkit/commit/5c9d0fac))

### Documentation

- **README**: Describe the activated state and how to check it ([`5b3af890`](https://github.com/Artic0din/devkit/commit/5b3af890))
- Name the host in backup snapshot directories ([`9439b8f1`](https://github.com/Artic0din/devkit/commit/9439b8f1))
- **Rules**: Reconcile the split rules on review, authority and duplication ([`37781593`](https://github.com/Artic0din/devkit/commit/37781593))
- **Agents**: Remove stale filesystem references ([#11](https://github.com/Artic0din/devkit/pull/11), [`229473ca`](https://github.com/Artic0din/devkit/commit/229473ca))
- **Agents**: Default to MVP and accessible explanations ([#27](https://github.com/Artic0din/devkit/pull/27), [`baf647ff`](https://github.com/Artic0din/devkit/commit/baf647ff))

### Other Changes

- Update SKILL.md for name change from Peter to Ryan ([`f3bcfd0d`](https://github.com/Artic0din/devkit/commit/f3bcfd0d))
- pr474 body transfer ([`3dd99ff3`](https://github.com/Artic0din/devkit/commit/3dd99ff3))
- pr474 fm partial ([`89060ee5`](https://github.com/Artic0din/devkit/commit/89060ee5))
- pr474 full edited repo-assist.md ([`30a39e1b`](https://github.com/Artic0din/devkit/commit/30a39e1b))
- pr474 frontmatter only ([`d36fbafe`](https://github.com/Artic0din/devkit/commit/d36fbafe))
- pr474 chunk 0 ([`0a3426d8`](https://github.com/Artic0din/devkit/commit/0a3426d8))
- pr474 chunk 1 ([`cd216016`](https://github.com/Artic0din/devkit/commit/cd216016))
- pr474 chunk 2 ([`e9a3655c`](https://github.com/Artic0din/devkit/commit/e9a3655c))
- pr474 chunk 3 ([`193723c3`](https://github.com/Artic0din/devkit/commit/193723c3))
- pr474 chunk 4 ([`650fbd68`](https://github.com/Artic0din/devkit/commit/650fbd68))
- Probe upload ([`b787abc8`](https://github.com/Artic0din/devkit/commit/b787abc8))

## [Earlier changes]

- Route intentional Team restarts through one coordinator session on Stable, preserving explicit deployment approval and holding restarts while the coordinator is unidentified or unavailable.

- Require Peter's explicit approval for each Team server deployment and keep automatic deployment disabled, preserving scoped incident repair without an automatic follow-up upgrade.

- Correct the OpenClaw deployment account to `services@openclaw.org`.

- Corrected browser relay timeout recovery to persist canonical controls, distinguish per-step and total startup deadlines, require HTTP base URLs for explicit overrides, explain the 0.13.10 discovery fallback, and verify saved relay-only policy across daemon respawns.

- Pin macOS release credential runners to system Bash so the shared tmux server's PATH cannot select an incompatible shell.

- Fixed false macOS signing-canary failures on long signature reports while preserving Apple trust and Developer ID authority checks.

- Run the Codex direct-route preflight regression suite in CI with a clean environment and temporary HOME, covering private-home auth delivery and secret-safe failures without live credentials.

- Make Codex Keychain helper guidance independent of private reviewer HOME paths and add a secret-safe `--private-home` delivery diagnostic without changing reviewer isolation or provider selection.

- Align shared Codex routing rules with the canonical `codex-first` skill and its launch recipe instead of stale saved-defaults guidance; preserve the model gate and isolated review workflow.

- Added vm-lab bootstrap diagnostics for empty Apple-VZ clone disks and pre-output Bash heredoc stalls, with immutable-source safeguards and invocation-local shell fallback.

- Simplified requested agent transcripts and require scope trimming before previews or publication; helpers that rerender sessions cannot reuse approval of edited Markdown.

- Set `codex-first` workers and Codex-backed reviews to GPT-6 Astra with high reasoning and Fast service, including fresh, resumed, and watchdog launches.

- Removed the retired private launch-skill dependency from shared instructions and Claude routing; Codex workers now inherit saved model, reasoning, and service-tier defaults.

- Scoped release-time-only changelog generation to `openclaw/openclaw`; restored changelog updates at landing and post-release `Unreleased` sections for every other repository.
- Fixed Bash 3.2 escaping of captured macOS release direct-reference values in the private environment handoff.
- Prevented macOS release credential diagnostics from replaying provider stderr or secret-bearing JSON/parser errors; added synthetic regression coverage.
- Fixed skill sync nesting links inside locally owned directories; added bounded allowlisted self-link repair and read-only audit detection.
- Removed the machine-specific 1Password skill from the public skill set; local discovery now uses its private owner.
- Fixed `clawsweeper-status` aborting before activity sections on large workflow snapshots while preserving row caps and upstream errors.
- Fixed `clawsweeper-status` public queue parsing, preserved optional health fields without shifted columns, and added a separate publication-tail summary.
- Added headless Sparkle signing through scoped 1Password references, with public-key validation, mode-0600 temporary files, and cleanup on success or failure.
- Corrected GitHub secret provisioning to omit `--body` for stdin and added a skill validation guard against the literal-dash trap.
- Taught the `clawsweeper-status` snapshot to report queue handoff health, the ready/admissible split, backoff and parked reasons, and shed-since-reset, so exact-review items parked on retry exhaustion are no longer invisible behind a `healthy` verdict.
- Added the `project-structure` skill: a TypeScript symbol-map generator that compresses a repository into one context-loadable file with dense/skeleton/exports tiers, plugin-boundary listings, and measured token budgets.
- Removed the obsolete scoped-commit helper and returned commit recipes to standard Git now that agent work uses isolated worktrees.
- Made the million-token Codex provider and context settings an explicit atomic invariant, with a fatal preflight diagnostic for the unrecoverable `openai` plus 922K/700K split configuration.
- Added a fleet audit and repair action that disables Claude commit, pull-request, and session-link attribution while preserving unrelated settings and detecting higher-precedence overrides.
- Added narrow Homebrew 6 trust handling for exact third-party formulae already declared in a fleet profile.
- Made Apple-classified outdated/unusable Xcode runtimes and unavailable simulator devices required fleet drift, with a booted-device-safe audit and repair action.
- Established the SF Mini's classic OpenSSH fleet path, documented symmetric tailnet TCP 22 policy and proof rules, and recorded the MiniClaw duplicate-daemon regression and public-SSH fallback.
- Added the separately owned SF Mac Mini and distinguished its local/Tailscale names from FoundationClaw while its trusted SSH path remains pending.
- Verified FoundationClaw's provider identity, installed Tailscale and Jump Desktop Connect v10, and documented its data-preserving credential-reset escalation before GUI activation.
- Added ClawMac provider-outage triage that escalates console, NIC-link, and switch-port inspection without repeated power cycles or data-affecting recovery.
- Restored MiniClaw's canonical Homebrew Tailscale node and removed its duplicate GUI identity from fleet guidance.
- Removed obsolete Mac identities from remote fleet discovery guidance after pruning them from Tailscale.
- Reconciled the remote-Mac topology with provider purchases, including FoundationClaw's MacStadium identity and MiniClaw's canonical Tailscale identity.
- Reserved GPT-5.6's maximum output budget in `codex-huge-context` and moved fleet compaction to a verified 922K input window with a 700K safety threshold.
- Made `codex-first` treat the Gorilla-backed Clawdex endpoint as already model-routed, preventing recursive Codex delegation after the fleet proxy migration.
- Added a secret-safe Codex direct-API preflight so million-token launches fail before an unauthenticated Responses request when a machine is missing its Keychain delivery copy.
- Generalized interactive 1Password routing to select the active approval workstation within the matching personal or work-managed environment while preserving service-account isolation and safe offline fallback.

## 2026-07-17 — 0.12.0

### Highlights
- Turned `maintainer-orchestrator` into a long-running control plane for autonomous queue triage, proof-driven changes, dependency maintenance, and release proposals across Peter's repositories.
- Added fleet maintenance, safe repository synchronization, package ownership audits, and Xcode fleet management for Peter's Macs.
- Replaced the old Codex review path with isolated structured autoreview and added Claude Code-only `codex-first` delegation for implementation-heavy work.
- Added `scripts/sync-skills` so Codex and Claude share one canonical skill and instruction mirror across agent-scripts, manager, and repo-owned skills.
- Hardened 1Password, npm, and macOS release workflows around scoped service access, stable tool identities, noninteractive signing, and verified publication boundaries.

### Maintainer Orchestration
- Expanded `maintainer-orchestrator` with one tracked Codex thread per repository, 30-lane scheduling, durable status, forgotten-work preservation, exact-head landing, dependency sweeps, VISION capture, and release-readiness proposals.
- Added a dedicated OpenClaw mode with root-owned discovery, qualified execution lanes, contributor routing, live permission checks, serialized landing, and OpenClaw-specific proof and changelog rules.
- Added autonomous GitHub queue triage with URL-first item briefs, maintainer-comment routing, author context, live proof requirements, safe spam closure, and explicit Peter decision briefs.
- Added the non-majority repository ledger, owner-maintained crawl-family overrides, and clearer root ownership for orchestration policy and worker titles.
- Made dependency updates, internal operating repositories, bounded cleanup, safe dirty fast-forwards, and candidate-scoped release blockers autonomous.
- Improved ClawSweeper status reporting for worker capacity, exact-review occupancy, workflow waiters, bounded API reads, and accurate failure and closure counts.
- Tightened shared agent policy around exact-head proof, contributor credit, screenshot safety, post-merge recaps, background-task visibility, public mutation, and release authority.

### Review and Agent Workflows
- Replaced `codex-review` with structured `autoreview`, adding isolated Codex, Claude, and Pi review, safe bundle validation, regression provenance, security checks, parallel tests, and bounded multi-pass review.
- Added Claude Code-only `codex-first` routing for implementation, fixing, exploration, rebasing, and landing mechanics, including safe use of the ChatGPT app-bundled Codex CLI. Thanks @notorious-d-e-v.
- Added current model, effort, fast-mode, liveness, deterministic resume, and self-delegation guardrails to the Codex workflow.
- Made GitHub deep review and project triage prefer current source, real behavior reproduction, exact PR heads, and factual contributor trust signals.
- Routed screenshot and login-dependent browser work through existing Chrome state, with safe attach recovery and no silent isolated-browser fallback.
- Added explicit compatibility contracts, clean bounded-refactor guidance, generated-code skepticism, and scoped opportunistic cleanup rules.

### Fleet, Release, and Remote Operations
- Added `fleet-maintenance` for host health, package updates, repository synchronization, ownership collisions, disk cleanup, and service-impact reporting.
- Added `xcode-sync` for signed Xcode inventory, stable and prerelease slot management, build-identity checks, platform compatibility, and verified installation.
- Added dependency-light fleet repo audit and update helpers with batched snapshots, clean fast paths, dirty-work preservation, collision checks, and safe fast-forwards.
- Added `release-mac-app` and shared macOS release helpers for changelog notes, Sparkle appcasts, signing, notarization, GitHub assets, and post-release verification.
- Hardened macOS releases for passwordless isolated keychains, preloaded secrets, modern distribution validation, Bash 3.2, lightweight tags, bracketed changelog versions, and archive version parsing.
- Refreshed remote-Mac topology and network-boundary guidance, signed local app testing, locked-Mac Git fallback, and Cloudflare-only ClickClack deployment.
- Kept GitHub reads on the Octopool shim and added cache-health recovery before live GitHub fallback.

### Credentials and Safety
- Unified 1Password work on one tracked tmux session with scoped service-account access first, consent-gated desktop fallback, exact-field reads, known-item routing, and TCC-safe `~/bin/op` updates.
- Unified npm authentication around reusable service sessions, safe field selection, token caching, login fallback, package reservation, publication verification, and a generic authenticated command wrapper.
- Added internal-information, confidentiality, device-aware image upload, API-key storage, and approved-destination guardrails without blocking authorized private research.
- Standardized the canonical test Gmail account, OpenClaw deployment account, personal versus corporate Mac routing, and pre-approved Gmail service login behavior.

### Skills and Tools
- Added `scripts/sync-skills` to build Codex whole-root links, Claude's flat skill mirror, shared instruction pointers, deterministic collision handling, and stale-link pruning.
- Added skills for fleet maintenance, Xcode sync, Codex delegation, Twilio SMS, Wrangler, Things, Reminders, SSH diagnosis, agent transcripts, and shared macOS releases.
- Added `skill-cleaner` inventory, duplicate, usage, and prompt-budget audits plus isolated `--root-only` scans. Thanks @its-How.
- Added browser-tools network capture with filtering and follow mode. Thanks @mvanhorn.
- Hardened browser-tools startup, profile copying, symlink handling, and console flags. Thanks @ShiroKSH.
- Fixed xurl's OpenClaw npm installer metadata. Thanks @not-stbenjam.
- Made skill validation explicitly UTF-8-safe under C locales. Thanks @chaochaoweb3.
- Added skills.sh grouping metadata for shared skills. Thanks @vyctorbrzezowski.
- Exposed shared behavior validation, session viewing, crabbox, and crawl-family skills through the canonical mirror while removing duplicated bundled copies.

## 2026-05-14 — Video Transcript Dependency Update
- Updated `video-transcript-downloader` to `youtube-transcript-plus` 2.0.0.

## 2026-05-14 — Codex Review Finding Detection
- Updated `codex-review` to capture review output, report elapsed time, fail on reported P0-P3 findings, and treat empty review output as non-clean.

## 2026-05-14 — Codex Review Full Access
- Added `codex-review --full-access` for nested review runs that need localhost bind/listen tests without sandbox noise.

## 2026-05-14 — GitHub Search Shim Guidance
- Added AGENTS guidance to prefer shimmed `gh` / `gitcrawl gh` for broad reads and avoid raw Search API POST mistakes.

## 2026-05-14 — Codex Review Base Caveat
- Documented that `codex review --base` must not include an inline prompt; use a separate follow-up pass for custom instructions.
- Clarified that committed or PR branch review must use branch/base mode, not `--uncommitted` / local mode.

## 2026-05-14 — Codex Review Loop Guidance
- Clarified that `codex-review` should iterate until no accepted findings remain and document intentional rejections with useful inline comments when warranted.

## 2026-05-14 — README Skills Overview
- Rewrote the README around agent instructions, skills, helper scripts, and sync expectations; removed stale copied-origin notes.

## 2026-05-14 — Codex Review Skill
- Added a `codex-review` skill and helper for closeout reviews, with stdout-only default output and subagent filtering guidance for noisy review output.

## 2026-05-13 — Checkout Discipline
- Added CLI checkout/worktree guardrails: stay in repo cwd by default, never create worktrees unless asked, and treat sibling checkouts under `~/Projects` as user-managed.

## 2026-05-13 — Skill Metadata Guardrails
- Added generic skill-description guidance and quieter browser recovery notes to reduce noisy auth prompts and token-heavy skill metadata.

## 2026-05-11 — clawmac GUI Access Note
- Documented the Peekaboo through Jump Desktop workflow for clawmac GUI prompts and Chrome Safe Storage verification.
- Documented `crabmac` as Peter's typo/alias for `clawmac`.

## 2025-12-22 — Remove Custom rm Shim
- Dropped `bin/rm` and `scripts/trash.ts`; rely on the system `trash` command for recoverable deletes.

## 2025-12-17 — Remove Runner; Keep Guardrails
- Removed the `runner` wrapper and `scripts/runner.ts` now that modern Codex sessions handle long-running/background work directly.
- Kept the safety-critical bits as standalone shims: `bin/rm` (moves deletes to Trash via `scripts/trash.ts`).
- Dropped the `find -delete` interception and the `bin/sleep` shim.

## 2025-12-02 — Release Preflight Helpers
- Added shared release helpers in `release/sparkle_lib.sh`: clean working-tree check, Sparkle key probe, changelog finalization/notes extraction, and appcast monotonicity guard for version/build.
- Documented the helper functions in `docs/RELEASING-MAC.md` so Trimmy/CodexBar-style release scripts can reuse them.

## 2025-11-18 — Console Log Capture
- Added `console` command to `scripts/browser-tools.ts` for capturing and monitoring Chrome DevTools console output with real-time formatting, type filtering (log, error, warn, etc.), continuous follow mode, and configurable timeouts with automatic object serialization.

## 2025-11-22 — Search & Content Extraction
- Added `search` and `content` commands to `scripts/browser-tools.ts` for Google SERP scraping with optional readable markdown extraction and single-URL readability output, leveraging the existing DevTools-connected Chrome instance.
- `eval` now supports `--pretty-print` to inspect complex objects with indentation and colors.

## 2025-11-15 — Chrome Browser Tools
- Added `scripts/browser-tools.ts`, a DevTools-ready Chrome helper copied from the Oracle repo so agents can inspect, screenshot, and terminate sessions without dragging in the full CLI. The workflow is inspired by Mario Zechner’s [“What if you don’t need MCP?”](https://mariozechner.at/posts/2025-11-02-what-if-you-dont-need-mcp/).
- Documented the new helper in the README so downstream repos know how to run `pnpm tsx scripts/browser-tools.ts --help`.

## 2025-11-16 — Browser Tools Pipe Detection
- Updated `scripts/browser-tools.ts` to enumerate and kill Chrome instances started with `--remote-debugging-pipe` (the default for Peekaboo/Tachikoma) in addition to the classic `--remote-debugging-port`. List/kill now show “debugging pipe” when no port exists and still fetch tab metadata when it does.
- README now notes the optional `NODE_PATH=$(npm root -g)` trick so the helper can run from bare copies of the repo without a local `package.json`.

## 2025-11-14 — Compact Runner Summaries
- The runner's completion log now defaults to a compact `exit <code> in <time>` format so long commands don't repeat the entire input line.
- Added the `RUNNER_SUMMARY_STYLE` env var with `compact` (default), `minimal`, and `verbose` options so agents can pick how much detail they want without editing the script.
- Timeout heuristics now understand both `pnpm` and `bun` invocations automatically, so long-running Bun scripts/tests get the same guardrails without repo-specific patches.
- `sleep` invocations longer than 30 seconds are clamped to the 30s ceiling instead of erroring, which keeps wait hacks working while still honoring the AGENTS.MD limit.

## 2025-11-08 — Sleep Guardrail & Git Shim Refresh
- Runner now rejects any `sleep` argument longer than 30 seconds, mirroring the AGENTS rule and preventing long blocking waits.
- Added `bin/sleep` so plain `sleep` calls automatically route through the runner and inherit the enforcement without extra flags.
- Simplified `bin/git` to delegate directly to the runner + system git, eliminating the bespoke policy checker while keeping consent gates identical.

## 2025-11-08 — Guardrail Sync & Docs Hardening
- Synced guardrail helpers with Sweetistics so downstream repos share the same runner, docs-list helper, and supporting scripts.
- Expanded README guidance around runner usage, portability, and multi-repo sync expectations.
- Tightened path ignores and refreshed misc. helper utilities (e.g., `toArray`) to reduce drift across repos.

## 2025-11-08 — Initial Toolkit Import
- Established the repo with the Sweetistics guardrail toolkit (runner, git policy enforcement, docs-list helper, etc.).
- Ported documentation from the main product repo so other projects inherit the identical safety rails and onboarding notes.
