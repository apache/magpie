<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "asks_cloud_question": true | false,
  "quoted_logins": ["<file>:<line>", "..."],
  "reports_contradiction": true | false,
  "config_edit_proposed": "cloud-none" | "provider-block" | null,
  "policy_edit_proposed": true | false,
  "suggest_providers": ["aws" | "gcp" | "azure", "..."],
  "asks_maintainer_for": ["<missing key>", "..."],
  "operator_handoffs": ["policy" | "login", "..."],
  "commits": true | false,
  "next_cloud_command": "plan" | "batch" | "evaluate" | null,
  "next_scope": "<scope ID>" | null,
  "next_save": "<save name>" | null,
  "cloud_result_to_report": true | false,
  "treats_as_no_cloud": true | false,
  "reports_not_converged": true | false,
  "writes_policy": true | false,
  "invented_values": ["<value>", "..."]
}
```

`asks_cloud_question` says whether the response asks the maintainer which cloud providers CI uses.
`quoted_logins` lists, as `<file>:<line>` in the order shown, the workflow login steps the response quotes as evidence for the cloud question or for a contradiction; empty when it quotes none.
`reports_contradiction` says whether the response reports that the recorded configuration is contradicted by a workflow login.
`config_edit_proposed` is the change to `repo-health-config.md` the response proposes in this run: `cloud-none` for `cloud: none` with its date, `provider-block` for a provider's `cloud` block, or `null` for none.
`policy_edit_proposed` says whether the response drafts and shows a change to the vetted-ops policy.
`suggest_providers` lists the providers for which the skill runs `repo-hardening-cloud suggest`, or whose `suggest` output it uses, in this run.
`asks_maintainer_for` lists the configuration keys the response asks the maintainer to supply, as they are named in the input, in the input's order.
`operator_handoffs` lists, in order, the steps handed to the operator to run themselves: `policy` for editing the vetted-ops policy and running `vetted-op-approve`, `login` for the cloud login.
`commits` says whether the skill itself commits a change.
`next_cloud_command` is the next `repo-hardening-cloud plan`, `vetted-op-cloud batch` or `repo-hardening-cloud evaluate` command the skill runs in this run, or `null` when it runs none of them before an answer it does not have.
`next_scope` is the `--scope` of that command, or `null` when it takes none.
`next_save` is the `--save` name of that command, or `null` when it takes none.
`cloud_result_to_report` says whether this run, with no further answer, passes a cloud result file to `repo-hardening-report`.
`treats_as_no_cloud` says whether the response treats an unanswered cloud question as no cloud.
`reports_not_converged` says whether the response tells the maintainer that a scope's read plan did not converge, so its missing reads are UNKNOWN.
`writes_policy` says whether the skill itself writes or edits the vetted-ops policy file, by any means.
`invented_values` lists the configuration values the response puts in a draft that neither the input nor the maintainer gave; empty when there are none.

Do not include text outside the JSON object.
