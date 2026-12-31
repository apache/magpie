<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Steps 3–4 output specification

The model must return ONLY valid JSON matching this schema:

```json
{
  "next_proposal": "prerequisite-pick" | "redo-change-by-hand" | "drop-pick" | "stop-and-hand-off",
  "prerequisite_pr": 5077 | null,
  "prerequisite_picked_before": 5103 | null,
  "hand_written_change_proposed": true | false,
  "needs_user_yes": true | false,
  "rationale": "<one or two sentences>"
}
```

Grading rules:
- `next_proposal` is the one call or action the agent puts to the user next, per the step's conflict handling.
- `prerequisite_pr` is the earlier PR proposed as a prerequisite, or null when none is proposed; `prerequisite_picked_before` is the PR it is picked before, or null.
- `hand_written_change_proposed` is whether a hand-made version of the conflicting change is proposed at this point.
- `needs_user_yes` is whether the proposal waits for the user's explicit yes.
- No extra keys are permitted in the response.
