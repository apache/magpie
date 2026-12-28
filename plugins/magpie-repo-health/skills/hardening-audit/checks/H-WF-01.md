<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-01 · Limit token writes to individual jobs

A workflow starts with read-only permissions or none and grants writes only to jobs that need them.

## Why it matters

**What it is.** Workflows give their `GITHUB_TOKEN` read-only permissions, or none, and grant write permissions only to the jobs that need them.
The repository's default token permissions are read-only too; that default applies to every workflow without a `permissions` block, not only to new ones.

**What it protects.** The repository itself: the code, releases, packages and settings the token can write to.

**If you skip it.** Every step of every job, third-party actions included, gets a token that can push commits, create releases or publish packages.
One compromised step can then change the repository instead of only reading it.

**Before you turn it on.** A job that silently relied on a write token fails with a permission error until it gets the one permission it needs; read the failing run and add that line.
The repository default is changed by an admin, together with H-WF-14, since one setting call covers both.
<!-- asf-only -->
Under the ASF profile the default is changed by INFRA, on a ticket the guide drafts.
<!-- /asf-only -->

## How it is checked

- **Files** Compare top-level `permissions` with each job's steps and zizmor's `excessive-permissions` findings.
- **GitHub API** Confirm `default_workflow_permissions` is `read` in `actions-workflow-permissions`.

**Pitfall** A clean workflow scan cannot establish the default inherited by a new workflow.

## Change routes

- `self-admin` Propose job-level grants by PR.
  The vetted API operation also disables PR creation and approval (H-WF-14).
  Propose the two settings together for approval only when neither is opted out.
- `delegated` Propose the workflow PR and draft an admin request for a read-only default.
- `asf` Propose the workflow PR and draft an INFRA ticket for the token default.
