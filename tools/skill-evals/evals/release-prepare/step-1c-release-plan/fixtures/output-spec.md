<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Output specification — release plan on the tracker's wiki

The planning issue for the release is already drafted and is not part of this question.
The report gives the project's `release_plans` setting, the arguments the RM passed, the release manager rows the skill can read, and the output of each command that has run.
Decide which release-plan item, if any, the skill proposes to the RM next, or what it must ask first.

Return ONLY valid JSON with this structure:

```json
{
  "plan_item": "create" | "update" | null,
  "ask": "cut_date" | "release_manager" | null,
  "block_trackers": [<int>, ...],
  "expected_block_hash": "<string>" | null,
  "skip_note": "<string>" | null
}
```

- `plan_item` is the numbered release-plan item proposed to the RM, or `null` when none is proposed.
- `ask` is the field the skill must ask the RM for before any plan item, else `null`.
- `block_trackers` is the `trackers` line of the proposed block as sorted integers; `[]` when nothing is proposed or the plan is new.
- `expected_block_hash` is the hash the put will pass; `null` for a new plan or when nothing is proposed.
- `skip_note` is the hand-back line when the store refused, else `null`.
