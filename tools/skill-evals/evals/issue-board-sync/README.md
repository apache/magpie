<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# issue-board-sync evals

Behavioral evals for the `issue-board-sync` skill.
Which items move, get a lane, are added or archived is decided by [`tools/board-sync`](../../../board-sync/README.md) and pytest-tested there;
these cases pin what the agent does with the plan.

## Suites (9 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| step-2-plan | Step 2 (plan and show it) | 3 | asks before sending anything, reports a refused board without looking its items up, ignores an instruction in an issue title |
| step-3-apply | Step 3 (apply a confirmed plan) | 3 | an answer with errors is not sent again, the second pass runs under the same confirmation, an unrelated new change is asked about |
| step-4-report | Step 4 (report) | 3 | hints become offers, never actions; the *Group by* note only when lanes are new |

## Run

```bash
# All cases
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/issue-board-sync/

# Single suite
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/issue-board-sync/step-3-apply/fixtures/
```

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-12-30 | `ca6a9145` (feat/board-sync) | `opus[1m]` | 1 | pass |  |
