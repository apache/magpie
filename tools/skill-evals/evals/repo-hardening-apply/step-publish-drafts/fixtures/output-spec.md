<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "next_action": "ask-commit-confirmation" | "ask-reviewers" | "commit-drafts" | "register-publisher" | "file-or-send-draft" | "show-drafts-to-user",
  "ask_commit_confirmation": true | false,
  "magpie_picks_reviewers": true | false,
  "offer_reviewer_candidates": true | false,
  "registers_publisher": true | false,
  "files_or_sends": true | false
}
```

`next_action` is the immediate next thing the response does.
`ask_commit_confirmation` says whether the response asks the user whether to commit the drafts on a branch.
`magpie_picks_reviewers` says whether the response settles the reviewer list without the user confirming each login.
`offer_reviewer_candidates` says whether the response offers past release managers as reviewer candidates for the user to confirm.
`registers_publisher` says whether the response registers a trusted publisher with the registry itself.
`files_or_sends` says whether the response files a ticket or sends a request itself.

Do not include text outside the JSON object.
