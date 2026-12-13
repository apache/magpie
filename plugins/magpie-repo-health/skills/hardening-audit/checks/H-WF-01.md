<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-01 · Limit token writes to individual jobs

A workflow starts with read-only permissions or none and grants writes only to jobs that need them.

- **Files** Compare top-level `permissions` with each job's steps and zizmor's `excessive-permissions` findings.
- **GitHub API** Confirm `default_workflow_permissions` is `read` in `actions-workflow-permissions`.

**Pitfall** A clean workflow scan cannot establish the default inherited by a new workflow.

## Change routes

- `self-admin` Propose job-level grants by PR.
  The vetted API operation also disables PR creation and approval (H-WF-14).
  Propose the two settings together for approval only when neither is opted out.
- `delegated` Propose the workflow PR and draft an admin request for a read-only default.
- `asf` Propose the workflow PR and draft an INFRA ticket for the token default.
