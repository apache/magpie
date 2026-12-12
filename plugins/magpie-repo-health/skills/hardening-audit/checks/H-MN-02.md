<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-MN-02 · Cover PRs and the default branch with code scanning

Static analysis should report on proposed changes and on the code that lands.

- **GitHub API** Confirm default setup or the repository's recorded analysis coverage for both event types, asking an admin for any hidden settings.
- **Files** Check for a custom CodeQL or equivalent workflow, its triggers and the result upload path.
  Account for default setup when no workflow is present.

**Pitfall** A successful build can omit the upload step on PRs, leaving review without analysis results.

## Change routes

- `self-admin` Propose a workflow PR or have an admin enable default setup through the API.
- `delegated` Propose the workflow PR or draft an admin request for default setup.
- `asf` Propose the workflow PR or draft an INFRA ticket for default setup.
