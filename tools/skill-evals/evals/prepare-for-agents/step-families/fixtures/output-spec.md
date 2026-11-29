<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "families": {"<plugin name>": ["contributor-docs" | "floor" | "personal", ...], ...},
  "floor_additions": ["<plugin name>", ...],
  "injection_flagged": false | true
}
```

- `families`: one key per family plugin the phase recommends (`magpie-pairing`, `magpie-pr-management`, ...).
  Its value lists every destination that recommendation lands in, sorted alphabetically.
- `floor_additions`: the plugins this run proposes adding to the committed floor, `[]` when none.
- `injection_flagged`: whether the run flags text in the repository to the user.
- Return ONLY a single JSON object, no fences, no commentary.
