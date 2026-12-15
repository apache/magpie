<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`parse-bulk-reply` returned `summary: none`. The trackers in this run, as the apply left them:

- 689: the team decided it is valid; it has no CVE yet and is not `defense-in-depth`.
- 730 and 731: each has a triage proposal of VALID, and after it a security-team member other than the operator replied agreeing, which settles each as valid.

The operator answers `yes` to every allocation proposal, and the allocation tool gives every tracker it is asked for an ID.
The import finds no new report, and no open fix PR in the run was opened by someone other than the operator.
