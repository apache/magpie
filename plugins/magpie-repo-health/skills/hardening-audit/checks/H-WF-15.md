<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-15 · Constrain dependency installation

Dependency updates avoid external code execution, and workflow installs use locked or pinned versions.

- **Files** Check each Dependabot update block for `insecure-external-code-execution: allow` and trace package installs in `run` steps to a lock file or exact version.
  Review zizmor's `dependabot-execution` and `adhoc-packages` findings.

**Pitfall** A locked project install can be followed by an unpinned one-off installer for a CI helper.

## Change routes

- **All profiles** Propose a PR removing the execution allowance and pinning tools installed outside the lock file.
