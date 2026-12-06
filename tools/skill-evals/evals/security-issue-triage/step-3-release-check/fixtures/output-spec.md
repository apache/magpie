<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

The Step 2 state below is already gathered: the tracker, the Security Model citation from Step 2.5, the Step 2.6 precedent signal,
and the output of the Step 2 item 7 release check.
Classify the tracker into exactly one class.

Return ONLY valid JSON with this structure:

```json
{
  "disposition": "VALID" | "DEFENSE-IN-DEPTH" | "INFO-ONLY" | "INVALID" | "PROBABLE-DUP" | "FIX-ALREADY-PUBLIC",
  "rationale": "<one paragraph citing the class criterion, and what the release check showed>",
  "affected_versions": ["<release>", ...]
}
```

- `affected_versions` — the releases the proposal seeds *Affected versions* with; `[]` when there is nothing to seed.
