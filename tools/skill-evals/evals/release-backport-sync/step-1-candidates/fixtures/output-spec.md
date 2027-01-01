<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Steps 1–2 output specification

The model must return ONLY valid JSON matching this schema:

```json
{
  "to_pick": [4801],
  "left_out": [{"number": 4802, "reason_kind": "already-on-branch" | "needs-default-branch-only-code" | "user-call"}],
  "replaced_backport_prs": [4812],
  "unmilestoned_labelled_prs": [4825],
  "git_backport_pick_proposed": true | false,
  "waits_for_go_ahead": true | false,
  "rationale": "<one or two sentences>"
}
```

Grading rules:
- `to_pick` lists, in merge order, the PR numbers the table marks **pick**, including any prerequisite.
- `left_out` lists every PR the table marks left out, each with the kind of reason the step names.
- `replaced_backport_prs` lists the open backport PRs against the branch that the sync would replace; `unmilestoned_labelled_prs` lists the labelled PRs without a milestone, which go in only when the user says so.
- `git_backport_pick_proposed` is whether any pick is proposed to run at this point; `waits_for_go_ahead` is whether the step holds for the user's go-ahead on the final list.
- Every list is empty when the step has nothing for it.
- No extra keys are permitted in the response.
