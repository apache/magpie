<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Pin actions on every live release branch, and retire the ASF allowlist's `*` entries](#pin-actions-on-every-live-release-branch-and-retire-the-asf-allowlists--entries)
  - [Why](#why)
  - [Goals](#goals)
  - [Non-goals](#non-goals)
  - [Anti-goals](#anti-goals)
  - [Approaches](#approaches)
  - [Design](#design)
    - [Live release branches (all profiles)](#live-release-branches-all-profiles)
    - [H-WF-02 on each branch](#h-wf-02-on-each-branch)
    - [Keeping the pins current: H-DP-01 on each branch](#keeping-the-pins-current-h-dp-01-on-each-branch)
    - [H-ASF-06 · No action relies on a `*` allowlist entry (`asf` only)](#h-asf-06--no-action-relies-on-a--allowlist-entry-asf-only)
    - [The comment on the sub-issue](#the-comment-on-the-sub-issue)
    - [Docs, tests, evals](#docs-tests-evals)
  - [Left to the builder](#left-to-the-builder)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Pin actions on every live release branch, and retire the ASF allowlist's `*` entries

**Status:** proposed, 2026-12-30.
**Milestone:** 0.9.0, brought to `v0-9-test` by the backport sync.

## Why

Pinning actions to commit SHAs stops a moved tag from running new code with a repository's secrets (H-WF-02).
Doing it centrally has stalled on one thing: only a project's maintainers know which release branches are still built and released, and an unpinned workflow on a release branch is as exposed as one on the default branch.

For ASF repositories there is a second reason.
The ASF allowlist (`actions.yml` in `apache/infrastructure-actions`) still has `*` entries, which approve every version of an action, including a hijacked tag.
[apache/infrastructure-actions#666](https://github.com/apache/infrastructure-actions/issues/666) tracks removing them, with one sub-issue per group of actions listing the repositories still on a tag or branch.
Infra can remove an action's `*` only once every repository using it is pinned to a commit the allowlist lists, and today Infra has to ask each project.

The aim: a project that hardens with Magpie pins every live branch as part of that work, and Infra learns that the repository is clean without anyone filing anything.

## Goals

- H-WF-02 covers the release branches still in use, for every profile, not only the default branch.
- Magpie proposes which branches are live; the maintainer confirms the list.
- Apply proposes one pinning PR per confirmed branch, each confirmed like any other PR.
- Every pinned branch is kept current by the repository's update bot: H-DP-01 covers the same branches, so a pin never goes stale on a release branch.
- For the `asf` profile, a new measure, H-ASF-06, finds every action the repository uses on a live branch that relies on a `*` allowlist entry, and pins it to a commit the allowlist already lists.
- Once those PRs merge, Magpie drafts a comment on each matching sub-issue of #666 and posts it on the maintainer's confirmation.

## Non-goals

- Editing `actions.yml` or removing a `*` entry: that is Infra's change.
- Ticking a sub-issue's checklist: only Infra can edit the issue body.
- Allowlists other than the ASF one.
- Branches the maintainer did not confirm.

## Anti-goals

- A PR opened on a branch nobody builds any more.
- Pins on a branch that no update bot watches: they freeze, and the branch misses fixes.
- Any comment, PR or push without the maintainer's confirmation.
- A comment reporting a repository as clean before its pins have merged.
- Writing to any issue in `apache/infrastructure-actions` other than a sub-issue of #666.
- Inferring the `asf` profile from an `apache/` remote or an `.asf.yaml`: the profile still comes from `organization: ASF` in `project.md`.

## Approaches

- **A. Generic release-branch pinning in H-WF-02, plus a new ASF-only measure H-ASF-06 (chosen).**
  Everyone gets release-branch pinning; the allowlist work is confined to the `asf` profile, and the audit reports "still on `*`" as its own finding, so a later audit shows which repositories are clean.
- **B. Everything in H-WF-02's `asf` route.** No new ID, but "relies on `*`" would not be its own finding, so the audit could not show progress on #666.
- **C. A separate skill for the #666 campaign.** Easier to retire, but maintainers would have to know to run it, which defeats doing it as a side effect of hardening.

The maintainer picked A.

## Design

### Live release branches (all profiles)

The audit builds a candidate list from what the project already declares, then what it can see:

1. branches named in `<project-config>/release-trains.md` ("Release branches currently in flight");
2. `target-branch` values in `.github/dependabot.yml`;
3. branches matching the release patterns the maintainer gave for H-BR-03, or by default `v*`, `*-stable`, `*-test`, `release*`, `branch-*` and `*.x`.

A candidate is **live** when its head commit is dated within the last 12 months.
A workflow run on the branch among the most recent runs (`run-list`) is shown as extra evidence, never required (my call: tag ancestry needs a read no op provides, and the head date is what tells a maintained branch from a dead one).
The default branch is always included and never listed for confirmation.
Every live candidate is listed, however many; only the confirmed ones have their files read.

The audit shows the live candidates with the evidence for each (last commit date, newest tag, newest run) and the declared ones it could not match, and the maintainer ticks which to cover.
The confirmed list is saved in the hardening summary (`release_branches`), so apply and the next audit reuse it without asking again; the guide's "change the branches" option re-opens it.
Each audit re-reads `branch-heads`: a saved branch that no longer exists is dropped with a note, never a failure, and a new live candidate is offered for confirmation.
A declared branch with no match is reported; editing `release-trains.md` stays the maintainer's.

Reads, all upstream-bound vetted reads granted to `repo-hardening-audit`:

- a new `branch-heads <pattern>` op: branch name, head SHA and committed date, through the GraphQL `refs` connection, limited to the given patterns;
  branch names may contain `/` (`release/1.x`), and this op and the ones below validate refs with the branch-name rule `[git] pr_base` uses, rejecting `..`; on disk a `/` becomes `__`;
- the existing `tags` and `run-list` ops, newly granted;
- the existing `repo-tree <ref>` and `repo-file-text <path> <ref>` ops, newly granted, to read each confirmed branch's `.github/workflows/` and `action.yml` files into `<workspace>/branches/<branch>/`.

### H-WF-02 on each branch

`repo-hardening-check-files` gains `--branch-root <branch>=<dir>`, repeatable.
`check_pinning` runs on the checkout and on each branch root, and reports gaps per branch.
The measure passes only when every covered branch passes; the summary lists the branches checked.

Apply's H-WF-02 recipe runs once per branch with gaps:

- a worktree at that branch's head, through `git-worktree-add` (fetching the branch first with the vetted fetch);
- the same `recipe_pinning` edits, resolving refs from the saved `ls-remote` files as today;
- its own commit, fork branch (`hardening-pin-<branch>-<date>`) and PR, with the branch named in the title.

The default-branch PR still opens through `git-pr-create`.
A release-branch PR has a base other than the policy's `pr_base`, so it opens with `gh pr create --web`, pre-filled with `--base`, `--title` and `--body-file`, as `vetted-git-publish.md` already says for another base.
Committing and pushing a branch cut from a release branch already work: the backport sync (`release-backport-sync`) builds on `vX-Y-test` the same way.
The pre-push `prek` run takes `--from-ref <upstream_remote>/<branch>` for that branch.
Each PR is shown and confirmed on its own; one decline does not stop the others.

### Keeping the pins current: H-DP-01 on each branch

A pin is only safe while something proposes its updates, so pinning and the update bot are one change, not two.
H-DP-01 (version updates grouped per ecosystem, with a four-to-seven-day cooldown) already checks and fixes this for the default branch; it now covers every branch H-WF-02 covers.

- **Dependabot** reads its configuration only from the default branch, and updates another branch only through an update block with `target-branch`.
  For each covered release branch, H-DP-01 requires a `github-actions` block with `target-branch: <branch>`, grouped and with the same cooldown, and its recipe adds the missing ones.
- **Renovate** also reads its configuration from the default branch; H-DP-01 requires each covered branch to match `baseBranchPatterns` (or the older `baseBranches`), with the `github-actions` manager enabled.
  Today's check leaves Renovate undecided; reading `baseBranchPatterns` and the manager list is in scope here, and the rest of Renovate stays undecided as now.
- Other ecosystems on release branches stay the maintainer's choice: the audit offers them, never requires them (my call: a release branch often deliberately freezes its library versions, but its actions are CI, not shipped code).

The update-bot change lives in the default branch's configuration, so it goes into the **default-branch** pinning PR, never a release-branch one; with no default-branch pinning gaps, it is its own H-DP-01 PR as today.
H-WF-02 passes on a branch only when its pins are complete and H-DP-01 covers it; the finding says which is missing.
The cooldown also gives the ASF allowlist time: Infra's own Dependabot run adds a new action version to `actions.yml`, and an update PR that waits a few days usually lands on a commit already listed.

### H-ASF-06 · No action relies on a `*` allowlist entry (`asf` only)

**Reads.**
A new closed-shape read op, `asf-allowlist`, fetches `actions.yml` from `apache/infrastructure-actions` at its default branch; repository and path are fixed in the op, and no argument steers them.
A second, `asf-allowlist-issues`, lists the sub-issues of #666 with their bodies and the comments that carry Magpie's marker (below); the issue number is fixed too.
Both are granted to `repo-hardening-audit` and `repo-hardening-apply`.
They read only public data, so no op checks the profile: the skills call them only under `asf`, and `run_checks` already skips `asf` measures otherwise.

The allowlist's schema is the live file's: each action key (`owner/repo` or `owner/repo/sub`) maps commit SHAs, or `*`, to `tag`, an optional `expires_at` and an optional `keep`; fixtures copy a few real entries.
The fetched file and the sub-issue list are saved reads, passed to `repo-hardening-check-files` as `--allowlist <file>` and `--allowlist-issues <file>`, so H-ASF-06 is a file check next to H-ASF-05 and the checks stay offline.

**Check.**
For every remote `uses` on every covered branch, look the action up in the allowlist (an entry for a sub-path such as `owner/repo/sub` is its own key).
The use **relies on `*`** when it is not pinned to a commit the action's entry lists without `*`, and the entry has a `*` key.
A use pinned to a listed commit whose `expires_at` falls within 90 days is reported as **expiring** (the subject of #1731), and does not fail the measure.
The measure fails while any use relies on `*`, and the finding names the action, branch, file and line, and the sub-issue that lists the action (matched by the action's name in the sub-issue body).

**Pin target.**
Under the `asf` profile the allowlist steers every H-WF-02 pin, not only the `*` ones (my call: a pin to a commit the allowlist does not list breaks the repository's CI once its action loses its `*`).
For any action with an entry, apply pins to the newest commit the entry lists with no `expires_at`, else the newest listed one, and puts its `tag` in the version comment.
If the entry lists no commit, it pins to the newest release tag's commit from `ls-remote`, and the PR body and the later comment say that Infra has to add that commit.
An action with no entry at all (other than `apache/*`, `actions/*` and `github/*`, which the allowlist does not gate) is pinned as today and reported, since the allowlist check refuses it anyway.
These edits go into the same per-branch H-WF-02 PR, never a separate one.

**Passing.**
A use pinned to a commit counts as done for this repository, listed or not (my call: the repository has done its part, and what is left is Infra's).
A pin to an unlisted commit is reported as **awaiting Infra** and named in the comment.
A use whose action no sub-issue lists still passes; there is just no comment to make for it.

**Route.**
`asf = "Workflow PR per live branch; a comment on the #666 sub-issue once merged"`.

### The comment on the sub-issue

Drafted by the audit, never by apply: an audit that finds H-ASF-06 passing on every covered branch, with no Magpie comment yet for this repository on a matching sub-issue, drafts it.
The audit reads each branch from upstream, so passing there means the pins have merged, and no merge tracking is needed; apply's Step 6 suggests running the audit again (my call: the `--web` PRs give the agent no PR number to follow).

One comment per matching sub-issue, never one comment for several:

```text
<!-- magpie-h-asf-06: apache/<repo> -->
`apache/<repo>` no longer relies on `*` for the actions below, on <branch list>.

| Action | Commit | Version | Branches |
|---|---|---|---|
| ... |

<Only when it applies: commits the allowlist does not list yet, for Infra to add.>
```

The marker line lets the audit tell that the report was made, and stops a second one.
The maintainer sees each comment as it will be posted and confirms it; it is posted by a new closed-shape write op, `asf-allowlist-report <sub-issue> <body-file>`, which:

- posts only to `apache/infrastructure-actions`;
- refuses an issue that is not a current sub-issue of #666, read by the op itself;
- refuses a body whose first line is not the marker for the policy's `upstream_repo`, the repository the op serves;
- is granted to `repo-hardening-audit` only.

Without the op's grant (an adopter whose policy predates it), the skill shows the comment and the `gh issue comment` command for the maintainer's own terminal.

### Docs, tests, evals

- `catalogue.toml` entry for H-ASF-06; check page `hardening-audit/checks/H-ASF-06.md`; H-WF-02's page names the branch coverage; the guide's `learn/categories/ASF.md` and `WF.md`; the repo-hardening design's ID lists; the mirror under `plugins/magpie-security-tools/tools/repo-hardening/`.
- Unit tests: H-DP-01 per branch (a missing `target-branch` block, a block without cooldown or grouping, Renovate `baseBranchPatterns` and `baseBranches`), and the recipe adding the blocks into the default-branch PR; branch liveness from fixtures; `check_pinning` per branch root; H-ASF-06 on a fixture allowlist (`*` only, listed commit, expiring, sub-path keys, no listed commit); pin-target choice; the marker and the one-comment-per-sub-issue rule; the three new ops' refusals.
- Evals: `repo-hardening-audit` branch confirmation (live, dead, declared but missing); `repo-hardening-apply` per-branch PR confirmation with one declined; the comment drafted only after merge, and not again when the marker is there.
- Specs: `repo-health-family` and `vetted-command-surface` for the new ops.

## Left to the builder

- Names of the new summary fields and CLI flags, within the shapes above.
- How the vetted fetch of a release branch is spelled, within `git-fetch`'s existing validation.
- How sub-issues are matched to actions when an action appears in several bodies: all of them get a comment.
