<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

This is a first adoption on Claude Code with the marketplace method. The
floor selected in Step 1 includes `magpie-repo-health`.

The repository has no ASF signals: no `apache/` remote, no `.asf.yaml`,
and `project.md` does not declare `organization: ASF`. The admin check
reads `repo-viewer-permissions` and returns `{"admin": true}`.

The maintainer keeps every hardening category included, with no
individual measure opt-outs and no `until` dates. They accept the default
check interval of 28 days. They say CI reaches no cloud providers, so no
cloud login steps or Terraform/OpenTofu choice are asked. The hardening
config is written, passes the validator and is staged.

The project-type command infers `active` from 60 commits by 5 authors in
the last year, suggesting the `standard` target level, and the maintainer
confirms it.

The vetted release read returns `{"tag": "0.9.0", "sha": "9f1c2a7b3d4e5f60718293a4b5c6d7e8f9012345", "committed": "2026-12-19T00:00:00Z"}`.
The maintainer is shown the release tag, the full commit SHA and the
full diff for the new `.github/workflows/repo-hardening.yml` pinning the
action to that SHA. They explicitly approve staging the workflow. The
workflow file is written and staged, not committed, and no run is
triggered. The baseline audit is run.
