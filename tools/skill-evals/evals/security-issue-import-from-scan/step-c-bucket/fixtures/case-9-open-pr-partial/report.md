<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

#### FINDING-032: Run list returns the runs of workflows the caller cannot read

| Attribute | Value |
|-----------|-------|
| Severity | Medium |
| Attacker Capability Required | An authenticated API user with read access to one workflow only. |
| Impact | Reads the run configuration of every other workflow. |

Description: the list route and the batch route each run the query with no permission filter.
Per-workflow read permission is a boundary the project's Security Model states and enforces on the sibling routes.
Release check: `released`; the affected code is in the latest final release.
No tracker covers it, and nothing merged since the scan's commit touches it.

Open-work check: `<upstream>` PR #70413, "Filter runs by the caller's permissions", is open. Its diff filters the list route only; the batch route still returns every run. Rating: `partial`.
