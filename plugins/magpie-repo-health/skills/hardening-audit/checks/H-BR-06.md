<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-06 · Require the right code owners

Changes to `.github/`, settings files and release scripts need approval from their owners.

## Why it matters

**What it is.** A `CODEOWNERS` file that names who must approve changes to workflows, settings files and release scripts, and a branch rule that requires their approval.

**What it protects.** The files that decide what runs with the project's secrets and how releases are built.

**If you skip it.** A pull request that quietly edits a workflow can be approved by a reviewer who only looked at the code change, and the next run hands that workflow the project's secrets.

**Before you turn it on.** Changes to those paths wait for one of their owners, so name enough owners that someone is always available.
Owners need write access, or their approval does not count.
The last matching line in `CODEOWNERS` wins, so a catch-all further down silently replaces the specialists; the review rule itself is set by a repository admin.
<!-- asf-only -->
A commit-then-review project is not pressed to require code-owner approval: the guide asks how the project reviews changes and moves this measure accordingly.
<!-- /asf-only -->

## How it is checked

- **Files** Resolve the last matching pattern for each path in the base branch's effective `CODEOWNERS` file, checking `.github/`, the root and `docs/` in that order.
- **GitHub API** Verify the default branch requires code-owner review and the named owners have write access.

**Pitfall** A later catch-all can silently replace a specialist team, even for `CODEOWNERS` itself.

## Change routes

- `self-admin` Correct the patterns by PR and propose the code-owner review rule through the API.
- `delegated` Propose the pattern changes by PR and draft an admin request to require code-owner approval.
- `asf` Include the patterns and the `.asf.yaml` review rule in the PR.
