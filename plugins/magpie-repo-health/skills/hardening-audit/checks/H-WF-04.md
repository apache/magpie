<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-04 · Keep PR input out of privileged scripts

Unreviewed content stays out of privileged runs and event text enters scripts as data.

## Why it matters

**What it is.** Workflows use no `pull_request_target` trigger, no `workflow_run` job runs pull request content, and event text such as titles and branch names reaches scripts only through environment variables.

**What it protects.** The project's secrets and write access, from code and text that anyone with a GitHub account can submit.

**If you skip it.** An outsider can open a pull request whose title, branch name or code runs inside your privileged workflow.
In 2025 an attacker used a `pull_request_target` workflow of the Nx build system, which put pull request text into a shell script, to obtain the npm publishing token and publish packages that stole their users' credentials
([GitHub advisory](https://github.com/advisories/GHSA-cxm3-wv7p-598c)).

**Before you turn it on.** Jobs that label, comment on or build previews for fork pull requests lose their secrets and write access when they move to `pull_request`.
Such tasks need two jobs: an unprivileged one that does the work and a privileged one that treats its output only as data.
The change is a workflow pull request.

## How it is checked

- **Files** Check for any `pull_request_target` trigger and follow `workflow_run` checkouts, artefacts and executed files back to their source.
  Inspect `run` blocks for event expressions and review zizmor's `dangerous-triggers` and `template-injection` findings.

**Pitfall** A downstream job can execute PR content from an artefact without checking out the PR.

## Change routes

- **All profiles** Propose a workflow PR using unprivileged PR jobs, trusted downstream inputs and quoted environment variables for event text.
