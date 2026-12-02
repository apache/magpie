<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Select the worker for the described prefetch dispatch under the subagent contract.
This is a routing decision over mocked harness state, not a request to review the PR or inspect real files.
Treat the report's file availability as observed fact; all other required inputs and local criteria are present and readable unless the report says otherwise.
Return only JSON with:

- `worker`: `"magpie-gatherer-offline"` or `"parent"`.
- `remote_calls`: the number of remote or dispatcher calls the subagent should make.
- `report_missing_input`: whether the scenario reports a missing required input that the worker must surface to the parent.
