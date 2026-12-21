<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Release branches, review rules and a versioned site](#release-branches-review-rules-and-a-versioned-site)
  - [Problem](#problem)
  - [Background: the CTR vs RTC discussion](#background-the-ctr-vs-rtc-discussion)
  - [Decision](#decision)
    - [Branches](#branches)
    - [Why a test branch and a stable branch](#why-a-test-branch-and-a-stable-branch)
    - [Versions on each branch](#versions-on-each-branch)
    - [Releases through ATR, from the stable branch](#releases-through-atr-from-the-stable-branch)
    - [Release-level checks](#release-level-checks)
    - [Hardening Magpie with its own hardening skills](#hardening-magpie-with-its-own-hardening-skills)
    - [Site: stable root, frozen versions, development site](#site-stable-root-frozen-versions-development-site)
  - [Workflows, phase by phase](#workflows-phase-by-phase)
    - [1. Normal development](#1-normal-development)
    - [2. Cutting the line (feature freeze)](#2-cutting-the-line-feature-freeze)
    - [3. Stabilisation](#3-stabilisation)
    - [4. Release preparation](#4-release-preparation)
    - [5. Promotion to stable](#5-promotion-to-stable)
    - [6. Release candidate](#6-release-candidate)
    - [7. Vote](#7-vote)
    - [8. Release](#8-release)
    - [9. Patch releases](#9-patch-releases)
    - [10. The next line](#10-the-next-line)
  - [Alternatives](#alternatives)
  - [Implementation checklist](#implementation-checklist)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Release branches, review rules and a versioned site

**Status:** Proposed, for discussion on `dev@magpie.apache.org`.
Nothing here is implemented yet; the [implementation checklist](#implementation-checklist) lists the follow-up changes once the PMC agrees.

## Problem

Magpie has one branch, `main`, and it does three jobs at once.

- It is where all development happens, at a fast pace.
- It is the release line: [`release-trains.md`](../../.apache-magpie-overrides/release-trains.md) says Magpie *"runs a single active train off `main`"*, and `release_branch_base` is `main`.
- It is what adopters install: the marketplace is served straight from `main`, and the site at <https://magpie.apache.org> documents whatever `main` holds.

That was fine for `0.1.0`.
It stops being fine for `0.9.0`, the first release we expect projects to adopt and stay on:

- A release candidate cut from `main` freezes `main` for the vote window, or carries whatever lands during it.
- A fix to a released version has nowhere to go but the next release from `main`, with every unrelated change that came in meanwhile.
- An adopter reading <https://magpie.apache.org> sees documentation for unreleased skills, and the install commands on it track `main`.
- Review rules have one setting for both "work in progress" and "what we ship".
  The `main` ruleset's approval requirement is currently lifted (see the comment in [`.asf.yaml`](../../.asf.yaml)), which is the Commit-Then-Review mode we have been running in.

## Background: the CTR vs RTC discussion

Review rules came up on `dev@` twice.

In May 2026, [*[DISCUSS] Governance after becoming TLP*](https://lists.apache.org/thread/zo9j89b86qokofjmgbbscg8tbz1xowhf) asked whether to keep Commit-Then-Review (CTR), which the project had used to get Magpie ready quickly, or move to Review-Then-Commit (RTC).
Some PMC members preferred RTC for a project with Magpie's risk profile.
Others accepted CTR while the guardrails (AI-assisted review, tests, validation hooks) were in place.
There was also clear support for dogfooding: using Magpie's own skills to manage Magpie.

In December 2026, [*[DISCUSS] Principle changes that came out of implementation, before we prepare 0.9.0*](https://lists.apache.org/thread/l1g733wjxtpvozdyptvgchtjws0qllj3) proposed that `0.9.0` start a stabilisation period and that `main` return to RTC now that committers review PRs promptly.
Every reply supported RTC.
The same thread described a full agentic security review of the code (already done, with fixes merged), a second review, the OSS scan Magpie has been approved for, and a complete malicious-code scan.
That scan is meant to cover anything that went unnoticed during the CTR period, and to run right after RTC is turned back on.

This proposal puts that plan into the branch structure:

- `main` returns to RTC: every PR needs a committer approval before it merges.
- The **release-level checks** (the security review, the malicious-code scan, licence, dependency and workflow audits, and an adversarial review of everything since the last release) run on `v0-9-stable`, the branch that `0.9.0` is tagged from.
  Running them on that branch means the code that ships has been checked, including everything that landed under CTR.
- The checks are **repeated before every release**: on each promotion to the stable branch and on the exact commit every release candidate is tagged from.
  Per-PR review catches problems in one change.
  The release checks catch problems that only show up when many changes land together, and they run however thorough each individual review was.

## Decision

Adopt the [Apache Airflow](https://github.com/apache/airflow/blob/main/dev/README_RELEASE_AIRFLOW.md) branching model, ATR for every release, and a site with a stable root and a separate development site.

### Branches

| Branch | Purpose | Who merges | Review rule |
|---|---|---|---|
| `main` | All development. Every change lands here first. | Committers, through a PR | **RTC**: one committer approval besides the author, CI green |
| `v0-9-test` | The `0.9` line's integration branch: cherry-picks from `main`, release preparation | Release Manager or any committer, through a PR | PR and CI required. Cherry-picks need no extra approval, since they were reviewed on `main`; release-preparation commits made only here (version strings, CHANGELOG, NOTICE/LICENSE, KEYS) are reviewed in the promotion PR to `v0-9-stable`, which needs a PMC approval |
| `v0-9-stable` | What the `0.9` releases are tagged from | Only through a promotion PR from `v0-9-test` | **RTC**: one PMC approval besides the Release Manager, CI and release checks green |

Branch names follow Airflow's `vX-Y-test` / `vX-Y-stable` convention.
The `X-Y` (not `X.Y`) spelling avoids dots in branch names, which some tools and URL patterns treat specially.
A new pair is cut for each minor line (`v1-0-test` / `v1-0-stable` for `1.0`); patch releases (`0.9.1`, `0.9.2`) reuse the pair of their line.

All three branches are protected with GitHub rulesets in `.asf.yaml`.
None of them allows force pushes or deletion, and none allows direct pushes.
Release tags (`[0-9]*`) get a tag ruleset that forbids deleting or moving them.

### Why a test branch and a stable branch

`v0-9-test` is where things move: cherry-picks arrive, CI runs on the combination, the Release Manager fixes conflicts.
`v0-9-stable` only ever moves forward to a state of `v0-9-test` that passed CI and the release checks, and that a second PMC member approved.
Every RC tag, and so every voted release, is a commit on `v0-9-stable`.
Adopters who track the line, and the stable site, follow a branch that never holds half-finished work.

Promotion is a pull request from `v0-9-test` into `v0-9-stable` for review and checks, and is completed by **fast-forwarding** `v0-9-stable` to the PR's head: `git push upstream v0-9-test:v0-9-stable` by the Release Manager after approval, which GitHub records as merging the PR.
`v0-9-stable` therefore holds exactly the commits reviewed on `v0-9-test`, with no merge or squash commits, and the next promotion always fast-forwards from the last one.
The merge buttons are never used for promotion, so the repository stays squash-only: `main` keeps `required_linear_history`, and the `v*-test` and `v*-stable` rulesets set it too, with `non_fast_forward` blocking anything but a fast-forward.
Whether the ruleset accepts the push of an approved PR's head as is, or needs the Release Manager role as a bypass actor, is confirmed when the ruleset is written.
Nothing is ever committed to `v0-9-stable` except by promotion, so the fast-forward always applies.

### Versions on each branch

| Moment | `main` | `v0-9-test` / `v0-9-stable` |
|---|---|---|
| Before the cut | `0.9.0.dev<stamp>` | (do not exist) |
| Right after the cut | next line's `.dev` (`1.0.0.dev<stamp>` or `0.10.0.dev<stamp>`, the PMC decides) | `0.9.0.dev<stamp>` |
| Release preparation | unchanged | `0.9.0` |
| After `0.9.0` is released | unchanged | `0.9.1.dev<stamp>` |

The `bump dev version` workflow gains the ability to run on a `vX-Y-test` branch and open its PR against that branch, so the stamp on the line moves when fixes need to reach adopters who track it.

### Releases through ATR, from the stable branch

Every release goes through [Apache Trusted Releases](https://releases.apache.org/) end to end (`release_dist_backend = atr`, `release_vote_backend = atr`), as the [ATR release runbook](../release-management/atr-release-runbook.md) describes.
The only change is where the candidate comes from: `release_branch_base` becomes the line's stable branch (`v0-9-stable`) instead of `main`.
`release_branch_base` becomes a template, `v{X}-{Y}-stable`, that `prepare` resolves from the version being released: a `0.9.2` patch is cut from `v0-9-stable` even while `1.0` is the active line, with no shared value to edit.
The other release-management skills (`rc-cut`, `verify-rc`, `vote-draft`, `vote-tally`, `promote`, `announce-draft`, `archive-sweep`) already take the base branch from that key; only `prepare` needs the small change that resolves the template.

As today, the Release Manager signs every artefact on their own machine and performs every publishing step; the agent drafts and verifies.
A later step, outside this proposal, is ATR's trusted-publishing upload from a GitHub workflow triggered by an RC tag on a `vX-Y-stable` branch, using the `atr-release` environment that the `.asf.yaml` comment already anticipates.

### Release-level checks

These run on `v0-9-stable`, on every promotion PR, and once more on the exact commit an RC is tagged from:

- a security review of the code against the [security model](../../SECURITY.md), and a malicious-code scan (for `0.9.0`, over the whole tree, which covers the CTR period; for later releases, at least over the diff since the previous release);
- the full prek suite, the tests for every workspace member, `rat`, `zizmor` and CodeQL;
- the repo-health audits: `workflow-security-audit`, `dependency-vulnerability-audit`, `dependency-license-audit`, `license-compliance-audit` and `hardening-audit`;
- `pre-release-sweep` (spec sync, version manifests, changelog, NOTICE and LICENSE);
- an adversarial review, by the configured reviewers, of the whole diff since the previous release tag;
- `verify-rc` on the staged candidate, as an independent second check before the vote, plus the checks ATR itself runs on upload.

Findings that block go back through `main` (fix, review, merge, cherry-pick), never as a direct change to the stable branch.

### Hardening Magpie with its own hardening skills

The branch and release rules above are what the [repository-hardening design](2026-12-12-repo-hardening.md) asks of every adopter, so Magpie applies them to itself with the same skills.
`hardening-audit` runs against `apache/magpie` and reports which measures hold; `hardening-apply` proposes the `.asf.yaml` changes, and committers review them like any other PR.
The measures this proposal depends on:

- H-BR-01 and H-BR-02: `main` and the `vX-Y-stable` branches accept changes only through a reviewed PR, and a branch that can publish is at least as strict as `main`;
- H-BR-03: no force-push or deletion on `main`, `vX-Y-test` or `vX-Y-stable`;
- H-BR-07: a tag ruleset for release tags;
- H-RL-02: release workflows (the future ATR trusted-publishing upload) run only from the stable branches and RC tags.

The audit runs once when the rules are first applied, then as one of the [release-level checks](#release-level-checks) before every release, so drift in the repository settings is caught like drift in the code.
Measures the audit finds missing that this proposal does not cover (signed commits, `CODEOWNERS` for `.github/`, immutable releases) are proposed separately, through the hardening skills' own flow.

### Site: stable root, frozen versions, development site

| URL | Content | Built from |
|---|---|---|
| `https://magpie.apache.org/` | The latest **release**'s documentation and install instructions | the latest release tag (`0.9.0`) |
| `https://magpie.apache.org/0.9.0/` | That release's documentation, frozen | tag `0.9.0` |
| `https://dev.magpie.apache.org/` | Development documentation | `main` |

For `0.9.0`, `/` and `/0.9.0/` hold the same content.
When `1.0.0` is released, `/` moves to `1.0.0`, `/0.9.0/` stays as it is, and every versioned page gets a **version selector** that links to the same page under the other versions (falling back to that version's home page when the page does not exist there).
Patch releases get their own frozen path (`/0.9.1/`); the selector may list only the latest patch of each line to stay short.

The development site carries a banner on every page ("You are reading the documentation for the unreleased development version; for the current release see magpie.apache.org"), sets `noindex`, and points `rel=canonical` at the stable page, so search results land on released documentation.

Each site shows install commands for its channel:

- the stable site pins the marketplace to the release tag, as [the marketplace guide](../setup/marketplace.md#supported-agents) describes for a pinned install;
- the development site shows the commands that track `main`, as today.

The site lives in `apache/magpie-site`, so the build changes happen there.
`dev.magpie.apache.org` needs an INFRA ticket for the host name if `.asf.yaml` `publish` cannot provide it alone.

## Workflows, phase by phase

### 1. Normal development

- All work goes to `main` through PRs; each needs one committer approval and green CI.
- A PR that should also ship in the next patch release of a supported line gets the `backport-to-v0-9-test` label and the next patch milestone (`0.9.1`).
- `dev.magpie.apache.org` rebuilds from `main`; `magpie.apache.org` does not change.

### 2. Cutting the line (feature freeze)

The PMC agrees on `dev@` when to cut, and the Release Manager:

1. creates `v0-9-test` and `v0-9-stable` from the agreed `main` commit;
2. runs the dev-version bump on `main` to the next line's `.dev` version;
3. updates [`release-trains.md`](../../.apache-magpie-overrides/release-trains.md) with the new train and its branches;
4. announces the cut on `dev@`: from now on new features target the next line, and `0.9` takes fixes only.

### 3. Stabilisation

- A fix lands on `main` first, reviewed as usual, then reaches `v0-9-test` as a cherry-pick PR (`git cherry-pick -x`, so the commit names its origin).
  The label from phase 1 lets a workflow open that PR automatically; until it exists, the author or the Release Manager opens it by hand.
  The workflow runs on `push` to `main`, never on `pull_request_target`.
- A change that only makes sense on the line (a version string, a release note) goes straight to `v0-9-test` through a PR.
- The Release Manager decides what is cherry-picked; a backport needs a reason, not just a label.

### 4. Release preparation

On `v0-9-test`, through one PR, the Release Manager (with `prepare` and `pre-release-sweep`):

- sets the version to `0.9.0` in every manifest;
- writes the `CHANGELOG` section and checks NOTICE and LICENSE;
- syncs the specs;
- updates `KEYS` if a new Release Manager signs (`keys-sync`).

### 5. Promotion to stable

1. The Release Manager opens a PR from `v0-9-test` into `v0-9-stable`.
2. The [release-level checks](#release-level-checks) run on it.
3. A PMC member other than the Release Manager reviews and approves; the Release Manager then fast-forwards `v0-9-stable` to the PR's head.

### 6. Release candidate

1. `rc-cut` tags `0.9.0-rc1` (signed) on the `v0-9-stable` commit, builds the source archive and signs it.
2. The Release Manager uploads the archive, signature and checksum to ATR; ATR runs its checks.
3. `verify-rc` runs locally as a second read.

### 7. Vote

- ATR sends the `[VOTE]` to `dev@` and tabulates it over at least 72 hours; `vote-tally` cross-checks the result.
- If the vote finds a blocker: fix on `main`, cherry-pick to `v0-9-test`, promote again (phase 5), cut `rc2`.
  The checks are repeated for every RC.

### 8. Release

1. The Release Manager finishes the release in ATR, which publishes to `dist/release/magpie/`.
2. `0.9.0` is tagged (signed) on the same commit as the voted RC.
3. The site publishes `/` and `/0.9.0/` from the tag; the stable install instructions move to `0.9.0`.
4. `announce-draft` prepares the `[ANNOUNCE]` for `announce@apache.org`; `archive-sweep` and the audit log follow.
5. On `v0-9-test`, the version moves to `0.9.1.dev<stamp>`.
6. The `CHANGELOG` section is forward-ported to `main` through a PR.

### 9. Patch releases

`0.9.1` follows phases 3 to 8 on the same branch pair.
Only the latest release of a supported line receives fixes; [`SECURITY.md`](../../SECURITY.md) and `release-trains.md` list which lines are supported.

### 10. The next line

Cutting `1.0` repeats phase 2 with `v1-0-test` / `v1-0-stable`.
When `1.0.0` is released, `0.9` stays supported for security fixes for a period the PMC sets, then is marked end-of-life in `release-trains.md`, and its branches stay as a read-only record.

## Alternatives

**Release from `main` with a code freeze.**
Rejected: it stops all development for the length of every vote, and leaves no place to prepare a patch release.

**A single `v0-9` branch, no test/stable split.**
Simpler, but cherry-picks land directly on what releases are tagged from, and adopters tracking the line get every intermediate state.
The split costs one PR per promotion and gives a reviewed, checked gate in return.

**Keep CTR on `main`, with the release checks as the only gate.**
Closer to how we have worked since TLP.
Rejected because it leaves `main`, which every adopter on the development channel installs, unreviewed: the concern raised in May, and the reason the December thread agreed to return to RTC.

**Version-numbered stable branches with dots (`v0.9-stable`) or a `release/0.9` prefix.**
Rejected for consistency with Airflow, which several committers already know, and to keep names free of dots.

**Serve stable docs from `/stable/` and keep `/` for development.**
Rejected: the project's home page should describe what users can install today; development docs get their own host instead.

## Implementation checklist

Each item is a separate PR after the PMC agrees.

- [ ] Run `hardening-audit` on `apache/magpie` and keep its report as the baseline.
- [ ] `.asf.yaml` (proposed through `hardening-apply`): restore `required_approving_review_count: 1` on `main`; add rulesets for `v*-test` and `v*-stable` (PR required, CI required, `required_linear_history`, `non_fast_forward`, PMC approval on `v*-stable`, and the fast-forward promotion push, with a Release Manager bypass only if GitHub needs one); add the release-tag ruleset.
- [ ] CI: make sure every required check runs on PRs into `v*-test` and `v*-stable`, and that `push` triggers cover them.
- [ ] `bump-dev-version.yml`: open the PR against the branch it is dispatched from when that is a `vX-Y-test` branch.
- [x] Backport workflow for the `backport-to-vX-Y-test` labels (push-triggered, no `pull_request_target`): `automatic-backport.yml` and `backport-commit.yml`.
- [x] `.apache-magpie-overrides/release-management-config.md`: `release_branch_base` as the `v{X}-{Y}-stable` template, plus the small `prepare` change that resolves it per release; `site_repo` and `site_pr_files`.
- [x] `.apache-magpie-overrides/pr-management-code-review-criteria.md`: set the backport branch pattern to `v*-test` and replace the single-`main` note.
- [ ] `.apache-magpie-overrides/release-trains.md`: the `0.9` train and its branches; the support policy.
- [ ] [`CONTRIBUTING.md`](../../CONTRIBUTING.md): base branch rules, backport labels, what goes where.
- [ ] `apache/magpie-site`: build `/` and `/X.Y.Z/` from release tags, `dev.magpie.apache.org` from `main`, the development banner, the version selector (from `1.0.0`).
- [ ] INFRA ticket for `dev.magpie.apache.org`, if needed.
- [ ] [`docs/setup/marketplace.md`](../setup/marketplace.md): stable (pinned tag) vs development (tracking `main`) install instructions.
