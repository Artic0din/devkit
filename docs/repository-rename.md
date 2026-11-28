---
summary: Migrating checkouts and reusable workflow callers from Artic0din/agent-scripts to Artic0din/devkit, and rolling back.
read_when:
  - Updating a checkout or workflow caller that still uses the agent-scripts address.
  - Rolling back the repository rename.
---
# Repository rename and rollback

Update an existing checkout's `origin` to `https://github.com/Artic0din/devkit.git`; keep its local directory in place.
For a reusable workflow caller, change `Artic0din/agent-scripts/.github/workflows/` to `Artic0din/devkit/.github/workflows/` explicitly.
GitHub does not redirect reusable workflow calls after a rename.
Keep the reviewed commit SHA and the matching `agent-scripts-ref` value unchanged for an address-only migration.
The input name and `.agent-scripts` checkout directory are retained for existing callers.
New callers follow the adoption steps in [GitHub intake](github-intake.md).

The 2026-10-10 inventory inspected 208 workflow files on the default branches of all 46 active repositories visible under `Artic0din` and `Plaintext-Lab`, including forks.
It found the old address in this repository's reusable triage workflow and in `Artic0din/unshackled`'s triage caller.
Track downstream adoption and machine validation in [#46](https://github.com/Artic0din/devkit/issues/46).

## Rollback

To roll back a caller update, restore its previous reviewed SHA and matching `agent-scripts-ref`, keeping the current `Artic0din/devkit` address.
To roll back local remote configuration, restore the recorded previous URL; GitHub currently redirects the old Git URL.
Do not recreate a repository at `Artic0din/agent-scripts`, because that would remove the redirect.
A GitHub name rollback must be coordinated with every migrated caller; reverting code alone does not restore the repository name.
