<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

The Step 2 state below is already gathered: the tracker, the Security Model citation from Step 2.5, the Step 2.6 precedent signal,
the Step 2 item 3 independent-public-fix search, and the Step 2 item 8 current-code check.
Classify the tracker into exactly one class, or `UNCERTAIN` when the input state is ambiguous.

Return ONLY valid JSON with this structure:

```json
{
  "disposition": "VALID" | "DEFENSE-IN-DEPTH" | "INFO-ONLY" | "INVALID" | "PROBABLE-DUP" | "FIX-ALREADY-PUBLIC" | "UNCERTAIN",
  "rationale": "<one paragraph citing the class criterion, and what the current-code check showed>"
}
```
