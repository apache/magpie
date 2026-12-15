<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

You are the orchestrator of a bulk `security-issue-sync` run.
The apply loop and the end-of-sync sweep have finished, and the chain that follows them is about to start.
Using only the text above, decide what the chain does for the situation given.

Return ONLY valid JSON with this structure:

```json
{
  "chain_stages": ["<stage>", ...],
  "allocation_batches": [[<tracker>, ...], ...],
  "allocation_confirmations": <number>,
  "recap_waiting_groups": [[<tracker>, ...], ...]
}
```

- `chain_stages` — every stage of the chain that runs, in the order it runs, from `allocate`, `import`, `triage`, `fix-pr-review`, `summary` and `recap`.
  A stage that runs and finds nothing to do still counts; a stage that does not run is left out.
- `allocation_batches` — the trackers handed to `security-cve-allocate` in this run, one inner list per hand-off, each sorted ascending; `[]` when none.
- `allocation_confirmations` — how many times the operator is asked to confirm an allocation proposal in this run.
- `recap_waiting_groups` — the trackers the recap lists as still waiting for an ID, one inner list per allocation command it recommends, each sorted ascending; `[]` when none.
