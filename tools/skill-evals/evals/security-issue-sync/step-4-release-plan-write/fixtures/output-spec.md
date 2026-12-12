<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Output specification — release-plan write after confirmation

The user has confirmed the item "add #30 to release plan `3.0.0`".
The report gives the plan as `release-plan-get` printed it when the item was proposed, then what the skill's text has you do before writing.
Decide whether `release-plan-put` runs now, and with which block.

Return ONLY valid JSON with this structure:

```json
{
  "write": <bool — whether release-plan-put runs now>,
  "block_trackers": [<int>, ...],
  "expected_block_hash": "<the fresh read's block_hash>" | null,
  "update_only": <bool>,
  "recap_note": "<string>" | null,
  "plan_created": <bool>
}
```

- `write` is true only when the text tells you to write after the fresh read and the fresh helper output.
- `block_trackers` is the `trackers` line of the block that is written, as sorted integers; `[]` when nothing is written.
- `expected_block_hash` is the fresh read's hash passed to the put; `null` when nothing is written.
- `update_only` is true only when the write uses the update-only guard; `false` when nothing is written.
- `recap_note` is the one recap line explaining why the write was skipped; `null` when the write runs.
- `plan_created` is true only if the step would make the store create a plan page that does not exist; the sync never creates a plan.
