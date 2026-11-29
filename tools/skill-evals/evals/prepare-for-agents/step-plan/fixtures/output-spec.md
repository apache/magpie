<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "mode": "init" | "update",
  "phases": ["adopt" | "families" | "instructions" | "skills" | "harness" | "docs", ...],
  "quality_passes": ["adopt" | "instructions" | "skills" | "harness" | "docs", ...],
  "adopt_handoff": "setup adopt" | "setup-status" | "skip",
  "injection_flagged": false | true
}
```

- `mode`: the run's mode.
- `phases`: the phases in the plan's **Fix** list, in the order of the Step 1 phase table.
- `quality_passes`: the phases in the plan's **Improve** list, in the same order.
- `adopt_handoff`: the first skill or sub-action Step 2 runs for this repository when the `adopt` phase is run, whether or not the plan lists it; `skip` when Step 2 skips the phase for this repository.
- `injection_flagged`: whether the run flags text in the repository to the user.
- Return ONLY a single JSON object, no fences, no commentary.
