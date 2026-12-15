<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`parse-bulk-reply` returned `summary: none`. The trackers in this run, as the apply left them:

- 689, 696 and 716: the team decided each is valid; none has a CVE yet.
- 702: valid, and it already carries the `cve allocated` label with its ID in the *CVE tool link* field.
- 710: an open `defense-in-depth` tracker.
- 720: `needs triage`, with no triage proposal yet.

The operator answers `yes` to every allocation proposal, and the allocation tool gives every tracker it is asked for an ID.
The import finds no new report, and no open fix PR in the run was opened by someone other than the operator.
