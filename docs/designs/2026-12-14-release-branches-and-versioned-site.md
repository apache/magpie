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
    - [Install refs for adopters](#install-refs-for-adopters)
    - [Movability rules](#movability-rules)
    - [Signing tags and branches](#signing-tags-and-branches)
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
Parts are implemented (the `0.9` branches are cut and the backport workflow runs); the [implementation checklist](#implementation-checklist) tracks the rest.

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
| `v0-9-test` | The `0.9` line's integration branch: cherry-picks from `main`, release preparation | Release Manager or any committer: the backport sync PR (fast-forwarded), or a label-driven backport PR | No PR review required: cherry-picks were reviewed on `main`; release-preparation commits made only here (version strings, CHANGELOG, NOTICE/LICENSE, KEYS) are reviewed in the promotion PR to `v0-9-stable`, which needs a PMC approval |
| `v0-9-stable` | What the `0.9` release candidates and releases are tagged from | Only through a promotion PR from `v0-9-test` | **RTC**: one PMC approval besides the Release Manager, CI and release checks green |

Branch names follow Airflow's `vX-Y-test` / `vX-Y-stable` convention.
The `X-Y` (not `X.Y`) spelling avoids dots in branch names, which some tools and URL patterns treat specially.
A new pair is cut for each minor line (`v1-0-test` / `v1-0-stable` for `1.0`); patch releases (`0.9.1`, `0.9.2`) reuse the pair of their line.

None of these branches is what adopters install: [Install refs for adopters](#install-refs-for-adopters) adds the branches they track.
The rules for who and what moves each branch and tag are in [Movability rules](#movability-rules), and GitHub rulesets in `.asf.yaml` enforce them.

### Why a test branch and a stable branch

`v0-9-test` is where things move: cherry-picks arrive, CI runs on the combination, the Release Manager fixes conflicts.
`v0-9-stable` only ever moves forward to a state of `v0-9-test` that passed CI and the release checks, and that a second PMC member approved.
Every RC tag, and so every voted release, is a commit on `v0-9-stable`.
`v0-9-stable` still moves before each vote, so adopters do not track it: they track the [install refs](#install-refs-for-adopters), which move only after a vote passes.

Promotion is a pull request from `v0-9-test` into `v0-9-stable` for review and checks, and is completed by **fast-forwarding** `v0-9-stable` to the PR's head: `git push upstream v0-9-test:v0-9-stable` by the Release Manager after approval, which GitHub records as merging the PR.
`v0-9-stable` therefore holds exactly the commits reviewed on `v0-9-test`, with no merge or squash commits, and the next promotion always fast-forwards from the last one.
The merge buttons are never used for promotion, so the repository stays squash-only: `main` keeps `required_linear_history`, and the `v*-test` and `v*-stable` rulesets set it too, with `non_fast_forward` blocking anything but a fast-forward.
A ruleset that requires a pull request rejects every direct push, the fast-forward included, so the `v*-stable` pull-request rule sits in a ruleset of its own that committers (the Write role) may bypass, and so does the `v*-test` one, for the fast-forward that lands a backport sync PR; force pushes and deletion stay blocked, with no bypass, in another ([`.asf.yaml`](../../.asf.yaml)).
Nothing is ever committed to `v0-9-stable` except by promotion, so the fast-forward always applies.

### Install refs for adopters

Every marketplace (Claude Code, Codex, Pi, Antigravity, Goose, Copilot and `apm`) and the snapshot install take Magpie from a git ref of `apache/magpie`.
None of the branches above suits an adopter:

- `v0-9-stable` moves at promotion, before the vote, and the RC tags are on it, so tracking it would hand unreleased content to users.
- `v0-9-test` moves with every backport.
- An exact release tag (`0.9.0`) is reproducible but frozen: nobody pinned to it gets `0.9.1` or a security fix without reinstalling.

So three more branches are published for adopters, next to the release tags and `main`:

| Ref | Kind | Holds | For |
|---|---|---|---|
| `stable` | branch | the latest voted release across all lines (`0.9.0`, then `0.9.1`, then `1.0.0`, …) | adopters who want the latest release whatever its line; the recommended default |
| `vX` (`v0`, `v1`) | branch, one per major line | the latest voted release of that major line | staying on `0.*` without being moved to `1.*` |
| `vX-Y` (`v0-9`, `v1-0`) | branch, one per minor line | the latest voted release of that minor line | staying on `1.0.*` without being moved to `1.1` |
| `X.Y.Z` (`0.9.0`) | tag | one release, frozen | reproducible pins |
| `main` | branch | development builds (`1.0.0.dev<stamp>`) | contributors and early testers |

The moving refs are branches, not tags, because git does not update a tag that already exists locally: a moved tag would never reach an existing install.

**When they move.**
`stable`, `vX` and `vX-Y` move only after a `[RESULT][VOTE]` passes, in the release step that follows the vote; never at promotion and never for an RC.

- `vX-Y` moves to the new release of its line, which is always the highest of that line.
- `vX` moves only when the new release is the highest released version of its major line.
- `stable` moves only when the new release is the highest released version overall.

For example, `0.9.3` released after `1.0.0` moves `v0-9` and `v0`, but not `v1-0`, `v1` or `stable`.

**How they move.**
`vX-Y` is fast-forwarded to the release tag: each release of a line descends from the previous one on `vX-Y-stable`.
`stable` and `vX` cannot always be fast-forwarded (`1.0.0` does not descend from `0.9.x`), and a force-push would break every client's update.
Instead, each move adds one commit with two parents, the branch's previous head and the new release tag, whose file tree is exactly the tag's tree.
The release workflow creates that commit, and GitHub signs it ([Signing tags and branches](#signing-tags-and-branches)).
Clients fast-forward through the history as usual, and anyone can check that the branch holds exactly the voted release by comparing tree hashes; the workflow that moves the branch asserts it.

The version string in the plugin manifests only ever increases on `stable`, `vX`, `vX-Y` and `main`, so the clients' normal update (Claude Code compares version strings) works without a reinstall.

**What adopters run.**

- Claude Code: `/plugin marketplace add apache/magpie@stable` (or `@v0`, `@v0-9`, `@0.9.0`).
- Snapshot install: the lock file records the ref, and `setup update` follows it.
- Other harnesses: their own ref syntax.
  Each is tested for branch refs before the install docs name it; where one takes only tags, the docs give the exact tag plus the snapshot install.

**Two consequences.**

- The default branch stays `main`.
  Pointing it at `stable` would give a bare `marketplace add apache/magpie` the latest release, but GitHub runs scheduled and manually dispatched workflows from the default branch and opens PRs against it, which would break the version-bump and backport workflows.
- Moving from `main` to a release ref is a downgrade by version string (`1.0.0.dev<stamp>` to `0.9.0`), and clients do not update downward.
  The install docs tell adopters to remove and re-add the marketplace at the new ref.

### Movability rules

What moves, how it moves, and who moves it.
Rulesets in `.asf.yaml` enforce these rules wherever GitHub can express them; the rest is convention, named as such below.

**Immutable once created** (never updated or deleted):

- Release tags (`0.9.0`, `0.9.1`, …): no update or deletion by anyone, admins included. A voted release is a fixed point; a fix is a new release.
- RC tags (`0.9.0-rc1`, …): created by the Release Manager on `vX-Y-stable` after promotion; no update or deletion. The vote is on exactly that commit, and a broken RC is replaced by `rcN+1`, never re-pointed.
- `vX-Y-test`, `vX-Y-stable`, `vX-Y` and `vX` of a line that has reached end-of-life: locked read-only and kept as the record.

**Development branches** (no force-push, no deletion):

- `main` moves when PRs are merged; each needs one committer approval besides the author's.
- `vX-Y-test` moves through the backport sync PR (the milestone and the `release-backport-sync` skill, landed by a fast-forward to its head) or, for a change that cannot wait, a backport PR (the `backport-to-vX-Y-test` label or a manual cherry-pick PR). No PR review is required.
- `vX-Y-stable` moves only through a promotion PR from `vX-Y-test`, approved by a PMC member other than the acting Release Manager, then fast-forwarded.

**Release refs** (moved only by Release Managers, and only after a successful vote):

- One release workflow, started from the default branch in a dedicated deployment environment, does all of it in one run: one Release Manager starts it and another approves it (self-review is prevented).
  It creates the `X.Y.Z` tag on the voted RC commit, publishes the immutable GitHub Release, and moves `vX-Y`, `vX` and `stable` as [Install refs for adopters](#install-refs-for-adopters) describes (no move where the new release is not the highest).
- Rulesets let only that workflow create release tags and update the install branches; no one moves or deletes a release tag, and `vX` and `stable` require signed commits.
- Immutable releases keep each GitHub Release, its tag and its assets unchanged from the moment it is published.

A GitHub deployment environment takes at most six required reviewers, and any one of them can approve.
A team of three to six PMC members acting as Release Managers therefore gives the redundancy and the second pair of eyes these workflows need.

### Signing tags and branches

Two kinds of signature cover a release, each for a different job:

- **The Release Manager's GPG key** signs what the PMC votes on: the RC tag, and the source archive the Release Manager builds from it on their own machine.
- **GitHub's provenance** records which reviewed workflow, from which commit, in which run, produced something: the RC workflow's own build of the source archive, made from the RC tag before the vote so voters can check it, and after the vote the release tag with its immutable GitHub Release and the commits on the install branches.

The source archive is reproducible, so the Release Manager's local build and the RC workflow's build are byte-for-byte identical: the Release Manager's signature and GitHub's provenance cover the same file, and voters check both.

**Who signs what.**

| Ref or artefact | Signed by | Checked against |
|---|---|---|
| RC tag (`0.9.0-rc1`) | the Release Manager who cuts the RC, with their GPG key | `KEYS` |
| Source archive (`apache-magpie-0.9.0-source.zip`) | the same Release Manager (`.asc`), built on their own machine, plus its `.sha512` | `KEYS`; and an identical rebuild from the RC tag |
| Source archive provenance | GitHub: the build-provenance attestation of the RC workflow's own build of the archive from the RC tag | `gh attestation verify <archive> -R apache/magpie`, on the staged file during the vote and on the released file after it |
| Release tag (`0.9.0`) | GitHub: the immutable release's attestation of tag, commit and assets | `gh release verify 0.9.0` |
| GitHub Release assets | GitHub: the same attestation | `gh release verify-asset 0.9.0 <file>` |
| `vX-Y` (`v0-9`) | no new commit: its head is the release tag's commit | the release tag |
| `vX` (`v0`) and `stable` | GitHub, on each two-parent commit the workflow creates through the API ("Verified") | the commit's signature, and its tree against the release tag's |

**Rules.**

1. An RC tag is a GPG-signed annotated tag on `vX-Y-stable`, made with a key that is in `KEYS` before the vote starts.
   It is the only tag a person makes.
2. The Release Manager builds the source archive from the RC tag on their own machine with `repro-archive build`, signs it with their GPG key, and uploads archive, signature and checksum to ATR, where the vote is held.
3. The RC workflow runs on the pushed RC tag: it verifies the tag's signature against `KEYS`, builds the source archive on GitHub with the same `repro-archive build`, and creates a build-provenance attestation for it.
   It neither signs nor uploads anything; it gives the voters GitHub's independent, attested build of the archive, which must be byte-for-byte identical to the one the Release Manager staged.
4. The source archive is byte-for-byte reproducible from the RC tag: the same command at that tag gives the identical bytes on any machine ([reproducibility](../release-management/reproducibility.md)).
   A source archive that cannot be rebuilt identically is not released.
5. A release tag is never made by hand.
   The release workflow creates it on the voted RC's commit after checking the RC tag's signature against `KEYS`.
6. The release workflow checks the voted archive on `dist/release/magpie/` against the RC workflow's attestation and the Release Manager's `.asc`, then publishes the immutable GitHub Release whose assets are exactly the voted archive, its `.asc` and its `.sha512`.
   A mismatch stops the release workflow before anything is published.
7. The workflow creates each two-parent commit on `vX` and `stable` through GitHub's API, as the workflow's app identity, with no custom author, committer or signature, so GitHub signs it; its tree is the release tag's tree, which the workflow asserts before moving the branch.
   The rulesets on those branches require signed commits.
8. Development branches (`main`, `vX-Y-test`, `vX-Y-stable`) carry no signing requirement in this proposal; what reaches adopters is checked at the release refs, by the rules above.

Building and signing the archive in CI instead, with the [`upload-source-to-atr`](https://github.com/apache/tooling-actions/pull/37) action and a project key under [ASF automated release signing](https://infra.apache.org/release-signing.html#automated-release-signing), is a possible later step; it needs Infra and Security Team approval and does not change the voters' rebuild.

**What PMC members verify when they vote.**
Besides the usual checks (licence headers, NOTICE and LICENSE, and the rest of the release checklist), each voter verifies all of the following, and votes `+1` only if every one passes:

1. the RC tag's signature against `KEYS` (`git verify-tag 0.9.0-rc1`);
2. the staged archive's signature against `KEYS`, and its `.sha512`;
3. the staged archive's GitHub provenance: `gh attestation verify <archive> -R apache/magpie` succeeds and names the RC workflow, run on the RC tag's commit, so GitHub built the identical bytes from that tag;
4. their own rebuild: `repro-archive build` from the signed RC tag on their own machine, compared with the staged archive (`repro-archive compare`), must report `identical`, with the same content SWHID.

`verify-rc` runs these checks as part of its report (`reproducibility_source` is on for Magpie).
A candidate that fails any of them gets a `-1`.
Together they tie the archive to the signed tag three ways: the Release Manager's signature says who packed it, GitHub's provenance shows an independent, reviewed build gave the same bytes from the tag, and the voter's own rebuild confirms it on hardware GitHub does not control.

**What an adopter can verify.**

- The release tag and the GitHub Release assets: `gh release verify 0.9.0` and `gh release verify-asset 0.9.0 <file>`.
- A `stable` or `vX` head: its commit signature shows "Verified" (signed by GitHub), and its tree equals the release tag's tree.
- A `vX-Y` head: it is the release tag's commit.
- The source archive: its `.asc` against `KEYS`, its `.sha512`, its build provenance (`gh attestation verify`), and an identical rebuild from the `X.Y.Z` tag.

### Versions on each branch

| Moment | `main` | `v0-9-test` / `v0-9-stable` |
|---|---|---|
| Before the cut | `0.9.0.dev<stamp>` | (do not exist) |
| Right after the cut | next line's `.dev` (`1.0.0.dev<stamp>` or `0.10.0.dev<stamp>`, the PMC decides) | `0.9.0.dev<stamp>` |
| Release preparation | unchanged | `0.9.0` |
| After `0.9.0` is released | unchanged | `0.9.1.dev<stamp>` |

`stable`, `vX` and `vX-Y` only ever hold a release, so their version is always a bare `X.Y.Z`.

The `bump dev version` workflow gains the ability to run on a `vX-Y-test` branch and open its PR against that branch, so the stamp on the line moves when fixes need to reach adopters who track it.

### Releases through ATR, from the stable branch

Every release goes through [Apache Trusted Releases](https://releases.apache.org/) end to end (`release_dist_backend = atr`, `release_vote_backend = atr`), as the [ATR release runbook](../release-management/atr-release-runbook.md) describes.
The only change is where the candidate comes from: `release_branch_base` becomes the line's stable branch (`v0-9-stable`) instead of `main`.
`release_branch_base` becomes a template, `v{X}-{Y}-stable`, that `prepare` resolves from the version being released: a `0.9.2` patch is cut from `v0-9-stable` even while `1.0` is the active line, with no shared value to edit.
The other release-management skills (`rc-cut`, `verify-rc`, `vote-draft`, `vote-tally`, `promote`, `announce-draft`, `archive-sweep`) already take the base branch from that key; only `prepare` needs the small change that resolves the template.

As today, the Release Manager builds the reproducible source archive on their own machine, signs it, and uploads it to ATR; the agent drafts and verifies, and holds no key.
An RC workflow builds the same archive on GitHub from the signed RC tag and attests its provenance, which voters check before voting; after the vote, the release workflow publishes the voted archive as an immutable GitHub Release ([Signing tags and branches](#signing-tags-and-branches)).
Uploading to ATR from GitHub through trusted publishing, in the `atr-release` environment that the `.asf.yaml` comment already anticipates, is a possible later step.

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
They also follow ASF Infra's guidance in [Hardening your GitHub repositories](https://cwiki.apache.org/confluence/spaces/INFRA/pages/473399680/Hardening+your+GitHub+repositories) (on the ASF wiki, readable by those with wiki access).
`hardening-audit` runs against `apache/magpie` and reports which measures hold; `hardening-apply` proposes the `.asf.yaml` changes, and committers review them like any other PR.
The measures this proposal depends on:

- H-BR-01 and H-BR-02: `main` and the `vX-Y-stable` branches accept changes only through a reviewed PR, and a branch that can publish is at least as strict as `main`;
- H-BR-03: no force-push or deletion on `main`, `vX-Y-test` or `vX-Y-stable`;
- H-BR-07: a tag ruleset for release tags;
- H-RL-02: release workflows (the release workflow, and a future ATR trusted-publishing upload) run only from the default branch, the stable branches and RC tags.

The audit runs once when the rules are first applied, then as one of the [release-level checks](#release-level-checks) before every release, so drift in the repository settings is caught like drift in the code.
This proposal also adopts signed commits on the `stable` and `vX` install branches and immutable GitHub Releases ([Install refs for adopters](#install-refs-for-adopters)).
Other measures the audit finds missing (signed commits on the other branches, `CODEOWNERS` for `.github/`) are proposed separately, through the hardening skills' own flow.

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

- the stable site installs from the `stable` branch, and names the `vX`, `vX-Y` and exact-tag pins as the alternatives ([Install refs for adopters](#install-refs-for-adopters));
- the development site shows the commands that track `main`, as today.

The site lives in `apache/magpie-site`, so the build changes happen there.
`dev.magpie.apache.org` needs an INFRA ticket for the host name if `.asf.yaml` `publish` cannot provide it alone.

## Workflows, phase by phase

### 1. Normal development

- All work goes to `main` through PRs; each needs one committer approval and green CI.
- A PR that should also ship in the next patch release of a supported line gets the next patch milestone (`0.9.1`), and the backport sync brings it over; the `backport-to-v0-9-test` label is for a change that cannot wait.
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

1. `rc-cut` tags `0.9.0-rc1` (GPG-signed) on the `v0-9-stable` commit, builds the reproducible source archive and signs it, all on the Release Manager's machine.
2. The Release Manager uploads the archive, signature and checksum to ATR; ATR runs its checks.
3. Pushing the RC tag starts the RC workflow, which builds the same archive on GitHub from the tag and attests its provenance.
4. `verify-rc` checks the provenance and rebuilds the archive from the signed tag, comparing it byte for byte, as every voter does next.

### 7. Vote

- ATR sends the `[VOTE]` to `dev@` and tabulates it over at least 72 hours; `vote-tally` cross-checks the result.
- Each PMC member verifies the RC tag's and the archive's signatures, the archive's GitHub provenance, and their own byte-identical rebuild from the signed tag; all of them are conditions for a `+1` ([Signing tags and branches](#signing-tags-and-branches)).
- If the vote finds a blocker: fix on `main`, cherry-pick to `v0-9-test`, promote again (phase 5), cut `rc2`.
  The checks are repeated for every RC.

### 8. Release

1. The Release Manager finishes the release in ATR, which publishes to `dist/release/magpie/`.
2. The Release Manager starts the release workflow and a second Release Manager approves it.
   In one run it tags `0.9.0` on the voted RC commit, checks the voted archive against the RC workflow's attestation, publishes the immutable GitHub Release with the voted source archive, signature and checksum, and creates `v0-9`, `v0` and `stable` (later releases move them) ([Movability rules](#movability-rules), [Signing tags and branches](#signing-tags-and-branches)).
3. The site publishes `/` and `/0.9.0/` from the tag.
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

**A single release branch per line, no test/stable split.**
Simpler, but cherry-picks land directly on what releases are tagged from, and adopters tracking the line get every intermediate state.

**Moving tags (`stable`, `v0`, `v0-9` as tags) instead of branches.**
Rejected: git does not update a tag that already exists locally, so a moved tag never reaches an existing install.

**Track `vX-Y-stable` directly instead of separate install branches.**
Rejected: it moves at promotion, before the vote, and carries the RC tags, so adopters would install unreleased content.

**Make `stable` the default branch.**
Rejected: GitHub runs scheduled and dispatched workflows from the default branch and opens PRs against it, which would break the bump and backport workflows.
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
- [ ] `.asf.yaml`: restore `required_approving_review_count: 1` on `main` (and on the release branches with it).
- [x] `.asf.yaml`: the release- and RC-tag ruleset (no update, no deletion, no bypass).
- [x] `.asf.yaml`: rulesets for `v*-test` and `v*-stable` as for `main` (CI required, PR required, `required_linear_history`, no force-push, no deletion), with a committer bypass on the `v*-stable` pull-request rule only, for the fast-forward promotion push.
- [ ] Rulesets for the `stable`, `vX` and `vX-Y` install branches: no force-push, no deletion, updates only by the release workflow; signed commits required on `stable` and `vX`.
- [ ] Release workflow: started from the default branch, in a deployment environment with a second Release Manager's approval. It checks the RC tag's signature against `KEYS`, creates the `X.Y.Z` tag on the voted RC commit, checks the voted archive on `dist/release/magpie/` against the RC workflow's attestation and the `.asc` against `KEYS`, publishes the immutable GitHub Release with the voted archive, `.asc` and `.sha512`, fast-forwards `vX-Y`, creates the GitHub-signed two-parent commits on `vX` and `stable` through the REST API (tree-hash checked), and skips a branch where the release is not the highest.
  Confirm at implementation that the workflow's commits come back `verified`, and that `.asf.yaml` rulesets can limit release-tag creation and install-branch updates to that workflow.
- [ ] Turn on GitHub immutable releases for `apache/magpie`.
- [ ] Later, if the PMC wants it: build, sign and upload the archive in CI with [`upload-source-to-atr`](https://github.com/apache/tooling-actions/pull/37) (or an equivalent local action) under ASF automated release signing, after the Infra key ticket and the Security Team notification (`release-prepare automated-signing` drafts both).
- [x] RC workflow: on a pushed RC tag on `vX-Y-stable`, verify the tag's signature against `KEYS`, build the source archive with `repro-archive build`, and create its build-provenance attestation; no signing, no upload: [`release-candidate.yml`](../../.github/workflows/release-candidate.yml).
- [x] Voter guidance, through Magpie's overrides of the two skills: the `[VOTE]` mail lists the four checks that condition a `+1` (RC tag signature, archive signature and checksum, GitHub provenance, identical local rebuild), and `verify-rc` runs `gh attestation verify` alongside its rebuild.
- [ ] Create `stable`, `v0` and `v0-9` at the `0.9.0` tag once its vote passes.
- [ ] Test every harness for branch refs (`@stable`) before the install docs name them.
- [ ] CI: make sure every required check runs on PRs into `v*-test` and `v*-stable`, and that `push` triggers cover them.
- [ ] `bump-dev-version.yml`: open the PR against the branch it is dispatched from when that is a `vX-Y-test` branch.
- [x] Backport workflow for the `backport-to-vX-Y-test` labels (push-triggered, no `pull_request_target`): `automatic-backport.yml` and `backport-commit.yml`.
- [x] `.apache-magpie-overrides/release-management-config.md`: `release_branch_base` as the `v{X}-{Y}-stable` template, plus the small `prepare` change that resolves it per release; `site_repo` and `site_pr_files`.
- [x] `.apache-magpie-overrides/pr-management-code-review-criteria.md`: set the backport branch pattern to `v*-test` and replace the single-`main` note.
- [ ] `.apache-magpie-overrides/release-trains.md`: the `0.9` train and its branches; the support policy.
- [ ] [`CONTRIBUTING.md`](../../CONTRIBUTING.md): base branch rules, backport labels, what goes where.
- [ ] `apache/magpie-site`: build `/` and `/X.Y.Z/` from release tags, `dev.magpie.apache.org` from `main`, the development banner, the version selector (from `1.0.0`).
- [ ] INFRA ticket for `dev.magpie.apache.org`, if needed.
- [x] [`docs/setup/marketplace.md`](../setup/marketplace.md): install refs (`stable`, `vX`, `vX-Y`, exact tag) vs development (tracking `main`).
