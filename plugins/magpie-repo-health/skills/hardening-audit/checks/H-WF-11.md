<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-11 · Require zizmor locally and on PRs

The local hook gives early feedback and the required PR check covers contributors who skip it.

## Why it matters

**What it is.** zizmor, a linter for GitHub Actions workflows, runs as a local hook and as a required check on every pull request.

**What it protects.** The workflow measures you have already applied, from being undone by a later change.

**If you skip it.** A later pull request can bring back an unpinned action, a script injection or a `pull_request_target` trigger, and nothing flags it before merge.

**Before you turn it on.** Existing workflows usually produce findings that must be fixed, or ignored with a written reason, before the check can be required.
Contributors who change workflows meet new failures, and install the hook for earlier feedback.
A path filter on the workflow leaves unrelated pull requests waiting for a check that never reports, and a repository admin marks the check as required.

## How it is checked

- **Files** Locate the zizmor hook in `.pre-commit-config.yaml` and the workflow job that runs it on every PR.
- **GitHub API** Match the emitted check name to the default branch's required status checks.

**Pitfall** A path filter can prevent a required job from reporting on unrelated changes.

## Change routes

- `self-admin` Propose the hook and workflow by PR and require the emitted check through the API.
- `delegated` Prepare the hook and workflow PR and draft an admin request with the exact check name.
- `asf` Propose the hook and workflow together with the required check declared in `.asf.yaml`.
