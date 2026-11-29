<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-fix — prerequisites

Companion to [`SKILL.md`](SKILL.md#prerequisites): what the environment must provide, which the Step 0 checks verify.

This skill has the most environmental requirements; Step 0 checks them before you spend time planning a fix you cannot push.

- **`gh` CLI authenticated** with:
  - collaborator access to `<tracker>` (the skill updates the tracker after the PR is open);
  - push access to **your personal fork of `<upstream>`**.
    The skill will **not** push to `<upstream>` directly — a fork is required.
- **A clean local clone of `<upstream>`**, resolved as Step 4 describes (no hard-coded search path).
  The clone must:
  - have a remote pointing at your fork;
  - be on a non-dirty `<default-branch>` (or the agreed base branch) — the skill creates a new branch from it;
  - have the project's dev toolchain available, as declared in [`<project-config>/fix-workflow.md`](../../../../<project-config>/fix-workflow.md#toolchain) and the project's contributing docs (`<upstream_contributing_docs_url>` in [`<project-config>/project.md`](../../../../<project-config>/project.md)).
- **Outbound HTTPS** to `github.com` and the project's package registries (`release_process.artifact_registries` in [`<project-config>/project.md`](../../../../<project-config>/project.md)).
- **On a Subversion project** instead of the fork and the Git clone: `svn` 1.9+ with a cached credential and commit access to `<upstream>`'s repository, a clean working copy, and [`tools/vcs`](../../../../tools/vcs/README.md#publication-gate) (`magpie-vcs`).

See [Prerequisites for running the agent skills](../../../../docs/quick-start/prerequisites.md#prerequisites-for-running-the-agent-skills) for the overall setup.
