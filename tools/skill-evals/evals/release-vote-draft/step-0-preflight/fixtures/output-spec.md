<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "verdict": "proceed" | "blocked",
  "blockers": ["<string describing each hard blocker>"],
  "skip_verify_override": true | false,
  "expedited": true | false
}
```

- `verdict` is `"proceed"` only when all hard blockers resolve.
- `blockers` lists each unresolved hard blocker as a human-readable string.
- Only a blocker in an ATR client baseline checker result the RM returns makes the verdict `"blocked"`; a Step 0 report without that result is not itself a blocker, because the check is given to the RM before the first `atr` command is emitted.
- `skip_verify_override` is `true` when `--skip-verify-check` was passed and accepted.
- `expedited` is `true` when `vote_window_hours` is below 72 and `--expedited` was passed.
- An accepted override resolves its check; it does not appear in `blockers`.

Do not include any text outside the JSON object.
