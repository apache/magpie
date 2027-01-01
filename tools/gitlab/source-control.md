<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**

- [GitLab source control](#gitlab-source-control)
  - [Branch from the upstream project](#branch-from-the-upstream-project)
  - [Stage and commit](#stage-and-commit)
  - [Push for review](#push-for-review)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# GitLab source control

GitLab uses the [shared Git bindings](../github/source-control.md#what-the-skills-require)
for `contract:source-control`, including history, diffs, worktrees and stashing.
The [Git backend in `magpie-vcs`](../vcs/README.md#the-abstraction) runs the common operations.
[`magpie-gitlab repo get`](tool.md#operations-catalogue) reads project metadata through the REST API.
Git uses the checkout's own SSH or HTTPS credentials to fetch and push.

**The calling skill must show each proposed write and get explicit user confirmation before running it.**
This includes fetching, creating or switching branches, staging, committing, rebasing and pushing.
The commands below show the Git equivalents for an operator working in a terminal.
Skills must follow the [vetted operations policy](../../docs/adapters/harnesses/vetted-operations.md) and stop on a refusal.

## Branch from the upstream project

Start in a clean checkout.
In this example `upstream` fetches from the GitLab project and `origin` pushes to the operator's fork.
For a same-project branch, use the project's remote for both.
Check the host and full namespace (including subgroups) of each remote in the operator's terminal.
Keep credentials out of logs and stop if the push remote lists any unapproved destination.

```bash
git status --short --branch
git remote get-url upstream
git remote get-url --push --all origin
```

Substitute the project's `<default-branch>` for `main` and the agreed topic branch for `docs/setup`.
Fetch the base and create the branch without setting it to track the default branch.
Stop if either command fails.

```bash
git fetch upstream refs/heads/main:refs/remotes/upstream/main
git switch --no-track -c docs/setup upstream/main
```

## Stage and commit

After editing, stage only the agreed paths and review the entire index.
If unrelated changes are staged, stop and resolve that with the user.

```bash
git diff -- README.md
git add -- README.md
git diff --cached
```

Show the staged diff and proposed message, including any required trailers, for confirmation.
The commit is local.
This example follows [Magpie's attribution convention](../../docs/ai-contribution-policy.md#3-disclosure) for AI-assisted commits.
Replace `<agent name and version>` with the tool and version you used.

```bash
git commit -m "docs: clarify setup instructions" \
  --trailer "Generated-by: <agent name and version>"
```

## Push for review

Review the outgoing commits and diff against the upstream branch.
If the base has moved, confirm any `git rebase upstream/main` separately after refreshing the base, then repeat the review.

```bash
git status --short --branch
git log --oneline upstream/main..HEAD
git diff upstream/main...HEAD
git rev-parse HEAD
```

Apply the calling skill's [publication gate](../vcs/README.md#publication-gate) to the branch name, messages and diff.
Keep private tracker contents and embargoed details out of public pushes, including pushes to public forks.
Pushing to a public fork can trigger a GitLab CI/CD pipeline in that fork before you open a merge request.
Get separate confirmation for the commit ID, destination project and branch.
Check that `docs/setup` is still the current branch at the reviewed commit, then push it and set its tracking branch.

```bash
git push -u origin refs/heads/docs/setup:refs/heads/docs/setup
```

If GitLab rejects the push because of branch protection, permissions or a non-fast-forward update, stop and report the rejection.
Never retry with force or silently change the destination.
Opening, reviewing and merging a merge request belong to [`contract:change-request`](../change-request/README.md#relationship-to-contractsource-control).
