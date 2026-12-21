<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-11 · Require a second release manager

Each registry upload should wait for a release manager other than the one who started it.

- **GitHub API** Check that the upload job's environment has required reviewers and prevents self-review.
- **Files** Find, in the upload job, a step that reads the run's approvals and fails when the person who started the upload approved it.

**Pitfall** When a start workflow dispatches the upload, the Actions bot triggers the run, so self-review prevention never sees the release manager who started it.

## Change routes

- `self-admin` Propose the workflow PR and set the environment's reviewers and self-review prevention by hand.
- `delegated` Pair the workflow PR with a draft request to the repository admins naming the environment and its reviewers.
- `asf` Propose the workflow PR with `required_reviewers` and `prevent_self_review` for the environment in `.asf.yaml`.
