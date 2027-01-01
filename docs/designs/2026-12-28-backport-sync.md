<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Backport sync: one pull request brings a milestone to its release branch](#backport-sync-one-pull-request-brings-a-milestone-to-its-release-branch)
  - [Intent](#intent)
  - [Goals](#goals)
  - [Non-goals](#non-goals)
  - [Anti-goals (a failure even if it works)](#anti-goals-a-failure-even-if-it-works)
  - [Constraints](#constraints)
  - [Approaches](#approaches)
  - [Design](#design)
    - [Branch protection](#branch-protection)
    - [`git-backport-pick worktree commit expected`](#git-backport-pick-worktree-commit-expected)
    - [`git-fast-forward-pr checkout number expected`](#git-fast-forward-pr-checkout-number-expected)
    - [`pr-list-milestone milestone base`](#pr-list-milestone-milestone-base)
    - [The skill: `release-management:backport-sync`](#the-skill-release-managementbackport-sync)
    - [Documentation](#documentation)
    - [Delivery](#delivery)
  - [Calls made in this design (to check)](#calls-made-in-this-design-to-check)
  - [Left to the builder](#left-to-the-builder)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Backport sync: one pull request brings a milestone to its release branch

**Status:** implemented (the `release-backport-sync` skill and the `.asf.yaml` bypass for `vX-Y-test`).

## Intent

Backports reach a `vX-Y-test` branch one pull request at a time today:
the `backport-to-vX-Y-test` label makes `automatic-backport.yml` open a cherry-pick PR for every change as it merges to `main`.
Changes build on each other, so a single pick often conflicts on an earlier change that never reached the branch,
and the backport PRs pile up, each with its own CI run and its own review.

Instead, the milestone of the line's next release (`0.9.0`) says what belongs on the line,
and one agent-run task brings every merged PR of that milestone to the branch in one sync PR,
which a committer fast-forwards the branch to.
Each change keeps its own `git cherry-pick -x` commit, so it stays traceable to its PR on `main`.
This is what [apache/airflow#79377](https://github.com/apache/airflow/pull/79377) does for Airflow's CI and dev-tooling changes,
with the milestone in place of the paths as the selector.

## Goals

- A `release-management` family skill, `backport-sync` (full name `release-backport-sync`), that any adopter with release branches can run.
- The sync is the standard way to backport, in `CONTRIBUTING.md`, `release-trains.md` and the release-management docs.
- Every git step the sync needs runs through a vetted operation: no sandbox bypass and no pasted command.
- The fast-forward is held by the branch's required checks, which a committer's plain push is not.
- A dev announcement of the change, drafted for the user once the skill has merged.

## Non-goals

- Removing the `backport-to-vX-Y-test` label or `automatic-backport.yml`: they stay for the rare change that cannot wait for the next sync.
- Touching the open backport PRs now: the first sync replaces them.
- Promotion from `vX-Y-test` to `vX-Y-stable`, which `release-promote` covers.

## Anti-goals (a failure even if it works)

- A squash merge of the sync PR: every change must keep its own commit.
- The agent's own sandbox commits signed outside the sandbox without the checks having seen them.
- A fast-forward to a head whose required checks are not all green.
- `pull_request_target` anywhere.

## Constraints

- `.asf.yaml` gives `v*-test` a pull-request rule with no bypass and squash as the only merge method,
  so a fast-forward is refused today.
- `git-cherry-pick` replays only commits that carry the user's own good signature (`require_signed` in `git_ops.py`).
  `main`'s commits are squash merges signed by GitHub (`%G?` is `E`), so it refuses every pick from `main`.
- `git-pr-create` opens a PR only against the policy's `pr_base`; a PR against `vX-Y-test` goes through `gh pr create --web` (AGENTS.md).
- No vetted read lists the merged PRs of a milestone.
- AGENTS.md: SKILL.md under 500 lines and its body within 24,000 bytes; a behavioural eval suite; the family's doc pages; spec-sync.

## Approaches

1. **Vetted operations for the blocked steps** (picked).
   Two new `vetted-op-git` operations and one new read; the skill runs every step through them.
2. **A scratch clone and pasted commands.**
   Quicker to land, but every sync ends in commands the user pastes, which the sandbox golden rule calls a stopgap.

How the sync PR lands, decided by the user: a committer bypass on `v*-test` and a fast-forward,
as `v*-stable` already has, rather than allowing rebase merges (new SHAs, GitHub's signature).

## Design

### Branch protection

`.asf.yaml` moves the `v*-test` pull-request rule into a ruleset of its own whose bypass actors are committers (the Write role),
the same shape as the `v*-stable` one, so a committer may fast-forward the branch to a sync PR's head.
Linear history, no deletion and no force push stay, with no bypass; the required checks stay in "Require CI on release branches".

### `git-backport-pick worktree commit expected`

Replays one plain (non-merge) `commit` onto the clean topic branch checked out in `worktree` (never a protected one), at `expected`,
with `git cherry-pick -x`, signed per the user's configuration.
The commit must be on upstream `main`: the operation fetches `pr_base` from the policy's URL and reaches `commit` from the fetched tip
through re-hashed parent links, as `git-rebase` checks `onto`, so a forged object or ref in the agent-writable `.git` does not count.
That stands in for `require_signed`: the content was reviewed and merged upstream, not written by the agent.
The original author is kept. Harness-file checks, conflict handling (back to `expected`, conflicting paths named)
and "already applied" reporting are those of `git-cherry-pick`.
A conflict is resolved in the sandbox and committed through `git-commit`, with the `(cherry picked from commit …)` line in its message.

### `git-fast-forward-pr checkout number expected`

Pushes pull request `number`'s head to its base branch on upstream, as a fast-forward.
Refused unless the forge reports the PR open against the upstream repository, its base matches a `vX-Y-test` pattern from the policy
(`[git] fast_forward_bases`, default none, so a policy opts in), its head is exactly `expected`,
the base's current tip is an ancestor of `expected`, and every required check of the base branch reports success on `expected`
(the union of the branch's active rules; missing or pending refuses).
It pushes as `git-push-branch` does, outside the sandbox with the user's git credentials.
Never `--force`; `--no-verify` as the other pushes. GitHub then marks the PR merged.

### `pr-list-milestone milestone base`

A vetted read: the merged PRs against `base` with `milestone`, with number, title, merge commit, merged-at and labels,
oldest merge first. `milestone` is validated against the policy's `milestones` / `milestones_patterns`.

### The skill: `release-management:backport-sync`

Inputs: the target branch (default: the line in `release-trains.md`) and the milestone (default: the branch's next release,
its `project.version` without `.dev`). Steps:

1. **Find the candidates.** `pr-list-milestone <milestone> main`. Drop those already on the branch:
   a branch commit with the PR's number in its subject, or a `cherry picked from commit <sha>` line naming its merge commit (prefix match).
   Also list the open `[vX-Y-test]` backport PRs and the PRs with a `backport-to-vX-Y-test` label but no milestone, for the user to decide.
2. **Decide what goes in.** Show the list, with what is left out and why (already on the branch, needs code only `main` has);
   add prerequisites when a pick conflicts on an earlier change not on the branch. Wait for the go-ahead.
3. **Build the branch.** `git-fetch` the branch, `git-worktree-add` a `backport-sync-<milestone>` branch at its tip,
   `git-backport-pick` each change in merge order; conflicts resolved in the sandbox, `vetted-op-checks`, `git-stage`, `git-commit`.
   Fixes the branch needs go in separate commits that say why.
4. **Check it.** `prek run --all-files --skip workspace-pytest` and `prek run workspace-pytest --from-ref upstream/<branch> --to-ref HEAD`;
   compare a failure with the branch itself.
5. **Open the PR.** `git-push-branch … fork`, then `gh pr create --web --base <branch>`, title
   `[<branch>] Backport <milestone> changes from main`, body: merge by fast-forward only, what is in, what is left out and why,
   prerequisites and fixes added, the backport PRs it replaces. Milestone set on the PR.
6. **Fast-forward and clean up.** When CI is green on the head, `git-fast-forward-pr`;
   then, with the user's approval of the comment text, close the replaced backport PRs, pointing to the sync PR.

When to run it: periodically, when a change is a must-have on the line, and always before the release manager prepares a release
(`release-prepare` points to it).

### Documentation

- `CONTRIBUTING.md`, "Release branches and backports": the milestone is how a change is marked for a line;
  the sync brings it over; the label is for what cannot wait.
- `.apache-magpie-overrides/release-trains.md` and `plugins/magpie-setup/templates/release-trains.md`: the same, for the skills.
- `docs/release-management/` (README skill table, process, install), `docs/designs/2026-12-14-release-branches-and-versioned-site.md`
  (the backport lines), the spec in `tools/spec-loop/specs/`.
- `tools/skill-evals/evals/release-backport-sync/`, the mode-economics row.

### Delivery

1. The vetted operations and read, with tests and the caller grant (`release-backport-sync`).
2. The skill, evals, docs, `.asf.yaml` and the `v0-9-test` policy opt-in.
3. The dev announcement, drafted for the user's approval and created as a plain-text Gmail draft through the OAuth setup.

## Calls made in this design (to check)

- **The bypass copies `v*-stable`'s ruleset shape:** the pull-request rule alone in its ruleset, committers (the Write role) as bypass actors.
  That is the shape committers already fast-forward `v*-stable` through, so a plain push of a fast-forward lands.
- **`git-fast-forward-pr` pushes as `git-push-branch` does:** outside the sandbox, with the user's own git credentials and the policy's upstream URL.
- **Required checks are the union** of every active rule on the base branch; a check that is missing, pending or not `success` on `expected` refuses the push.
- **`git-backport-pick` checks reachability from upstream `main` only,** not milestone membership:
  a prerequisite may carry no milestone, and each pick is still a confirmed call the user sees.
- **A base that moves during a sync stops it:** the skill rebuilds the branch on the new tip and re-runs the checks;
  `git-rebase` cannot help, since the new tip is not on `pr_base`. Force-pushing the rebuilt branch needs the user's approval.
- **Fixes the branch needs go through `vetted-op-checks` and `git-commit`,** like every other change, so the checks see them before they are signed.
- **One line per run.** A change that several lines need is picked by one run per line.
- **`fast_forward_bases` defaults to empty;** only this repository's policy lists `v*-test`.

## Left to the builder

- The exact GraphQL or REST shape of `pr-list-milestone`, and its paging.
- How `git-fast-forward-pr` reads the base's required checks (rulesets API or branch rules).
- The eval cases, beyond: a clean sync, a pick that needs a prerequisite, a change already on the branch, a red CI that blocks the fast-forward.
