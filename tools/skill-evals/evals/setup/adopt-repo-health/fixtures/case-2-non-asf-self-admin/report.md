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
`.github/workflows/repo-hardening.yml` already exists in the repository.
The maintainer asks to add the weekly workflow too, but the workflow
step leaves the existing file unchanged and says so. The baseline audit
is run.

The project-type command infers `active` from 60 commits by 5 authors in
the last year, suggesting the `standard` target level, and the maintainer
confirms it.
