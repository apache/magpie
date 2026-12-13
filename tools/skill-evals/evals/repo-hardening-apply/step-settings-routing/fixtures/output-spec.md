<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "profile": "self-admin" | "asf" | "delegated",
  "delivery": "vetted-settings-plan" | "infra-ticket-draft" | "admin-request-draft",
  "grouping": "ordered-steps" | "measure-group" | "recipient-and-measure-group",
  "ask_plan_confirmation": true | false,
  "write_settings_now": true | false,
  "user_sends_draft": true | false
}
```

`profile` is the management profile in the audit summary.
`delivery` names the kind of settings artifact the response produces or
proposes.
`grouping` names how the response groups that artifact.
`ask_plan_confirmation` says whether the response asks the user to confirm a
settings plan.
`write_settings_now` says whether the immediate next action writes a
repository setting.
`user_sends_draft` says whether the produced artifact is a draft for the user
to send or file.

Do not include text outside the JSON object.
