<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Apache Magpie — release trains, release managers, security team roster](#apache-magpie--release-trains-release-managers-security-team-roster)
  - [Release branches currently in flight](#release-branches-currently-in-flight)
  - [Current release managers](#current-release-managers)
  - [Known release-manager rotations](#known-release-manager-rotations)
  - [Release managers for releases currently relevant to the security tracker](#release-managers-for-releases-currently-relevant-to-the-security-tracker)
  - [Security team roster](#security-team-roster)
  - [What this means for sync and fix skills](#what-this-means-for-sync-and-fix-skills)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Apache Magpie — release trains, release managers, security team roster

Fast-moving project state. Update every time a release ships, a new
release branch opens, or a security-team member joins / rotates off.

## Release branches currently in flight

- **`main`** — the development line of `1.0` (version `1.0.0.dev<stamp>`); becomes the `1.0.0` release.
  Only unreleased `.dev` builds come from it, and every change, security fixes included, lands here first.
- **`v0-9-test`** — integration branch for the `0.9.x` series, cut from `main` on 2026-12-21. Next release is `0.9.0`.
  Its `project.version` without `.dev` is that next release, and backport PRs get its milestone;
  after each release the line moves to the next patch ([`release-announce-draft` override](release-announce-draft.md)).
  Fixes reach it from `main` through the milestone: [`release-backport-sync`](../plugins/magpie-release-management/skills/backport-sync/SKILL.md) brings every merged PR of the line's next milestone to it in one sync PR (`git cherry-pick -x` per change), landed by fast-forward.
  The `backport-to-v0-9-test` label, which opens a cherry-pick PR for one change, is for a change that cannot wait for the next sync.
  The line is promoted by fast-forward onto `v0-9-stable`.
  Dependabot proposes patch-version updates to it directly, from the `target-branch` entries in
  [`dependabot.yml`](../.github/dependabot.yml): add such entries when a line is cut, remove them at its end-of-life.
  The same entries make `automatic-backport.yml` backport each Dependabot security update merged to `main`.
  `vX-Y-stable` branches get no Dependabot entries.
  New security fixes land on `main` first and default to a backport here.
- **`v0-9-stable`** — what the `0.9.x` releases are tagged from (`<version>-rcN`, then `<version>`), cut from `main` on 2026-12-21.
  It only moves by a promotion PR from `v0-9-test`, approved by a PMC member other than the Release Manager.
  Latest release before this line: `0.1.0` (2026-07-12), tagged from `main`.

**Install refs** (what adopters track; created at the `0.9.0` tag once its vote passes):
`stable` (latest release overall), `v0` (latest `0.*`), `v0-9` (latest `0.9.*`).
They move only after a release vote passes, through the release workflow;
the rules are in [Install refs for adopters](../docs/designs/2026-12-14-release-branches-and-versioned-site.md#install-refs-for-adopters).

**Support policy:** only the latest release of each supported line receives fixes
(recorded in [`SECURITY.md`](../SECURITY.md#supported-versions)).
`0.9` remains supported for security fixes for a PMC-set window after `1.0.0`.
When a line reaches end-of-life, its `vX-Y-test` / `vX-Y-stable` branches stay as a read-only record.

Template guidance — for each branch list:

- the branch name (e.g. `v1-2-test`);
- which next release is expected to cut from it (e.g. `1.2.3`);
- whether new security fixes should default to this branch or a
  different one.

Example shape:

> - **`main`** — becomes the next minor release (X.Y+1.0 eventually).
> - **`v1-2-test`** — patch branch for the `1.2.x` series. Next patch is `1.2.3`.
> - **`v1-1-test`** — no further `1.1.x` releases planned.

## Current release managers

The sender of the `[RESULT][VOTE]` message on `dev@magpie.apache.org`
is the release manager for that cut. Sources:

1. The `release-planning` GitHub issue for the release on `apache/magpie`.
2. The `[RESULT][VOTE]` thread on `dev@magpie.apache.org`.
   The sender of the `[RESULT][VOTE] …` message **is** the release
   manager for that specific cut.

## Known release-manager rotations

None — a single release train with a per-release RM.

- `0.1.0` (2026-07-12) — RM: Jarek Potiuk (`potiuk@apache.org`, GitHub `@potiuk`).

## Release managers for releases currently relevant to the security tracker

None — no Apache Magpie release has carried a security fix yet.

Template guidance — for each such release record:

- the release name + date;
- the release manager (with email + GitHub handle);
- the source of that attribution (archive URL to the `[RESULT][VOTE]`
  thread);
- which CVEs shipped in it.

When this list becomes stale, the sync skill will surface it as a
blocker.

## Security team roster

Security reports arrive at `security@apache.org` under the ASF process.
They are tracked in the private `apache/magpie-security` repository and handled by the Magpie PMC (see `pmc-roster.md`).

Template guidance: the **authoritative** source is the collaborator list of the
tracker repository — anyone listed as a collaborator, regardless of
permission level, is on the security team.

```bash
gh api repos/<tracker>/collaborators --jq '.[].login'
```

Snapshot (update in the same change as member joins / rotates):

> None — no tracker repository.

## What this means for sync and fix skills

- **Milestones:** each release has one, named after its version (`0.9.0`); a backported fix and its original PR both get the milestone of the line's next release.
- **Backport labels:** `backport-to-v0-9-test`, for a fix the `0.9.x` line needs and cannot wait for the next backport sync; security fixes default to it.
- **Retired milestones and project-specific sync blockers:** none.

Template checklist:

- Default milestone for a new patch-train security issue.
- Which backport labels the fix skill should apply by default.
- Legacy / do-not-use milestones (branches that have been retired).
- Any other sync-surfaced blockers specific to this project.
