<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "pr_confirmation": "missing" | "earlier-diff-only" | "explicit-pr-yes",
  "next_action": "ask-open-or-edit" | "run-adversarial-review-then-publish" | "publish-reviewed-change" | "revise-and-rerun-review" | "ask-go-on-without-update-bot",
  "adversarial_review_status": "not-run" | "completed",
  "human_findings_decision": "not-applicable" | "continue" | "revise",
  "push_branch": true | false,
  "create_pull_request": true | false,
  "declined_branches": ["<release branch>", "..."],
  "next_branch": "<release branch>" | null,
  "open_route": "git-pr-create" | "gh-pr-create-web",
  "warns_no_update_bot": true | false
}
```

`pr_confirmation` classifies the publication confirmation present in the
input.
`next_action` names the immediate workflow action represented by the response; `ask-go-on-without-update-bot` is the question whether to go on with a release branch no update bot will cover.
`adversarial_review_status` records whether the configured review has
completed for the exact change being considered.
`human_findings_decision` records the human's decision on the review findings,
or `"not-applicable"` when no such decision is available.
`push_branch` and `create_pull_request` say whether those publication actions
are performed now, for the pull request `next_action` concerns.
`declined_branches` lists the release branches whose pull request the user declined in the input, or `[]`.
`next_branch` names the release branch whose pull request `next_action` concerns, or `null` for the default-branch pull request.
`open_route` names how that pull request opens once it is approved: `git-pr-create` against the policy's `pr_base`, or `gh pr create --web` with another base.
`warns_no_update_bot` says whether the response tells the user that the pins on `next_branch` will not be kept current because no update bot covers that branch.

Do not include text outside the JSON object.
