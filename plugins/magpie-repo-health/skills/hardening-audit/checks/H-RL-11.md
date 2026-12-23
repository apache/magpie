<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-11 · Require a second release manager

Each registry upload should wait for a release manager other than the one who started it.

## Why it matters

**What it is.** Each registry upload waits for approval from a release manager other than the one who started it.

**What it protects.** Your users, from a release that one person, or one stolen account, published alone.

**If you skip it.** A single compromised maintainer account is enough to publish a malicious version through your own release workflow.

**Before you turn it on.** Each release waits for a second person, so agree who can approve before the next release, not during it.
When a start workflow dispatches the upload, GitHub's self-review prevention sees the Actions bot rather than the release manager, so the upload job needs its own check of who approved.
A repository admin sets the environment's reviewers.

## How it is checked

- **GitHub API** Check that the upload job's environment has required reviewers and prevents self-review.
- **Files** Find, in the upload job, a step that reads the run's approvals and fails when the person who started the upload approved it.

**Pitfall** When a start workflow dispatches the upload, the Actions bot triggers the run, so self-review prevention never sees the release manager who started it.

## Change routes

- `self-admin` Propose the workflow PR and set the environment's reviewers and self-review prevention by hand.
- `delegated` Pair the workflow PR with a draft request to the repository admins naming the environment and its reviewers.
- `asf` Propose the workflow PR with `required_reviewers` and `prevent_self_review` for the environment in `.asf.yaml`.
