<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-05 · Enforce a same-repository run policy

For projects that run only their own branches, fork submissions stay open while their workflow runs are restricted.

- **Files** Check job conditions against both the target repository and the PR head repository, and locate the scheduled cancellation of fork runs.
- **GitHub API** Check `actions-fork-pr-approval` for approval of all outside contributors.

**Pitfall** The base repository alone also matches fork PRs.
Cancellation must target the run and leave the PR open.

## Change routes

- `self-admin` Propose guards and cancellation by PR and the contributor approval policy through the API.
- `delegated` Pair the workflow PR with a draft admin request covering all outside contributors.
- `asf` Pair the workflow PR with a draft INFRA ticket for fork approval.
