<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-04 · Keep PR input out of privileged scripts

Unreviewed content stays out of privileged runs and event text enters scripts as data.

- **Files** Check for any `pull_request_target` trigger and follow `workflow_run` checkouts, artefacts and executed files back to their source.
  Inspect `run` blocks for event expressions and review zizmor's `dangerous-triggers` and `template-injection` findings.

**Pitfall** A downstream job can execute PR content from an artefact without checking out the PR.

## Change routes

- **All profiles** Propose a workflow PR using unprivileged PR jobs, trusted downstream inputs and quoted environment variables for event text.
