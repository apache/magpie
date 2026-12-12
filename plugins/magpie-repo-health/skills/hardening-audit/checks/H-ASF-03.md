<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-ASF-03 · Confirm configuration after each merge

A merged configuration change still needs confirmation that the service applied it.

- **Files** Identify the merged `.asf.yaml` revision and the keys it changed.
- **GitHub API** Compare each declared value with a fresh read of the corresponding live setting and flag any unreadable field for confirmation.

Ask the committer to confirm whether commits@ received “Error while running github feature” after that merge.
If they cannot confirm, leave the mail check UNKNOWN.

**Pitfall** A green PR and silence on the list cannot establish that later rulesets took effect.

## Change routes

- `asf` Summarise the revision, mail findings and live differences for the committer to follow up.
