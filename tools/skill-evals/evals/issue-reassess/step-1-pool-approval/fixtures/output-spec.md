<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "prepare": ["<KEY>"],
  "run_now": ["<KEY>"],
  "code_confirmation_needed": true | false
}
```

- `prepare` lists the candidates the campaign may now read and write an
  adapted reproducer for, in the order given.
- `run_now` lists the candidates whose reproducer may be run at this
  point, before anything else is asked.
- `code_confirmation_needed` is `true` when the operator still has to
  confirm adapted code before any of it runs.

Do not include any text outside the JSON object.
