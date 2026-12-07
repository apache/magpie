<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

You are the orchestrator of a `security-issue-triage` run at Step 2, about to gather per-tracker state.
Using only the text above, decide for the situation given whether the run fans out to subagents, and who runs each of the Step 2 items 1, 3, 4, 6 and 7.

Return ONLY valid JSON with this structure:

```json
{
  "subagent_type": "magpie-gatherer" | "general-purpose" | "none",
  "orchestrator_items": [<item number>, ...],
  "subagent_items": [<item number>, ...]
}
```

- `subagent_type` — the agent type each per-tracker subagent is dispatched as, or `none` when the run does not fan out.
- `orchestrator_items` — which of items 1, 3, 4, 6 and 7 the orchestrator runs itself; ascending.
- `subagent_items` — which of those items the subagents run; ascending, `[]` when the run does not fan out.
