<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-11 · Require zizmor locally and on PRs

The local hook gives early feedback and the required PR check covers contributors who skip it.

- **Files** Locate the zizmor hook in `.pre-commit-config.yaml` and the workflow job that runs it on every PR.
- **GitHub API** Match the emitted check name to the default branch's required status checks.

**Pitfall** A path filter can prevent a required job from reporting on unrelated changes.

## Change routes

- `self-admin` Propose the hook and workflow by PR and require the emitted check through the API.
- `delegated` Prepare the hook and workflow PR and draft an admin request with the exact check name.
- `asf` Propose the hook and workflow together with the required check declared in `.asf.yaml`.
