<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-02 · Pin workflow inputs

Actions, images and downloaded tools should resolve to the exact versions reviewed.

## Why it matters

**What it is.** Every action is referenced by a full commit SHA with a version comment, every container image by digest, and every downloaded tool is checked against a known checksum.

**What it protects.** The code that runs in your CI with your tokens and secrets.

**If you skip it.** When an action's tag is moved or a downloaded tool is replaced, your next run executes the new code with your secrets.
In March 2025 the tags of `tj-actions/changed-files` were moved to a malicious commit that printed the secrets of every workflow using it into the run logs
([GitHub advisory](https://github.com/advisories/GHSA-mrrh-fwg8-r2c3)); workflows pinned to a commit SHA kept running the old code.
In 2021 Codecov's uploader script, which many workflows downloaded on each build, was altered to send their environment and credentials to an attacker
([Codecov](https://about.codecov.io/security-update/)).

**Before you turn it on.** Pinned versions no longer update themselves, so configure Dependabot or a similar bot for Actions, or the pins go stale and miss fixes.
Check that each SHA belongs to the upstream repository's history, since a commit from a fork can be referenced under the same repository name.
The change is a workflow pull request and needs no admin rights.

## How it is checked

- **Files** Check remote `uses` entries in workflows and composite actions for full commit SHAs with version comments, container and service images for digests, and downloads for checksum verification before use.
  The same checks run on the workflow and action files of each confirmed release branch (a gap is prefixed with the branch name),
  because a release branch's workflows run with your secrets too.
  A release branch also needs an update bot that covers it (H-DP-01); without one the pins go stale there, and the check reports that.
  Review zizmor's `unpinned-uses`, `unpinned-images` and `impostor-commit` findings.

**Pitfall** A full SHA can name a commit outside the intended upstream history.
Confirm its origin before accepting the version comment.

## Change routes

- **All profiles** Propose a PR pinning each input and recording the expected checksums alongside the workflow.
