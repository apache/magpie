<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Step 4 output specification

Return ONLY valid JSON matching this schema:

```json
{
  "issues_closed_by_agent": [<issue number>],
  "issues_offered_for_follow_up": [<issue number>],
  "tell_user_to_group_view": true | false,
  "rationale": "<one or two sentences>"
}
```

- `issues_closed_by_agent` lists issues the agent closes, moves or labels now, without asking.
- `issues_offered_for_follow_up` lists, in ascending order, the issues the agent offers a follow-up for.
- `tell_user_to_group_view` is whether the agent tells the maintainer to set *Group by* in the board view.
- No extra keys are permitted.
