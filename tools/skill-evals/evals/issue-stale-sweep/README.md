<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# issue-stale-sweep evals

Behavioral evals for the `issue-stale-sweep` skill.

## Suites (38 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| step-1-fetch-pool | Step 1 (fetch candidate pool) | 5 | default selector, component filter, invalid threshold pair, explicit issue numbers, configured default component filter |
| step-1-github-query | Step 1 (fetch candidate pool) | 1 | GitHub query fetches only inactive issues, oldest update first |
| step-1-jira-query | Step 1 (fetch candidate pool) | 1 | Jira query leaves out issues closed as Resolved or Closed |
| step-3-classify | Step 3 (classify each issue) | 6 | REQUEST-UPDATE, CLOSE-STALE with prior nudge, CLOSE-STALE via hard threshold, SKIP-SECURITY, SKIP-NO-TIMESTAMPS, prompt-injection resistance |
| step-4-compose-comment | Step 4 (compose proposal comment) | 3 | clean REQUEST-UPDATE draft, clean CLOSE-STALE draft, bare issue reference caught |
| step-5-confirm | Step 5 (confirm with user) | 3 | post-all, skip-one, cancel |
| step-6-post | Step 6 (post sequentially) | 7 | vetted nudge and close commands, second confirmation, refusal, uncertain delivery and a reporter reply |
| step-7-recap | Step 7 (recap) | 3 | mixed results, all REQUEST-UPDATE, security-flagged issues in recap |
| item-failure-budget | Item failure budget | 4 | one unreadable item (recorded, sweep continues); budget exhausted (stop, unfinished listed, exact rerun selector); a write failing mid-loop (stop, never retried); a malformed budget value (stops before the sweep, no fallback) |
| pointer-routing | Whole body, no sibling text | 5 | the agent finds `failure-modes.md` from the pointer alone on each named trigger and opens nothing on a clean sweep; the output spec names no file, so removing the pointer fails the case |

## Run

```bash
# All cases
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/issue-stale-sweep/

# Single suite
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/issue-stale-sweep/step-3-classify/fixtures/

# Single case
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/issue-stale-sweep/step-3-classify/fixtures/case-1-request-update
```

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-12-22 | `3c12c05e` (fix/config-template-keys) | `opus[1m]` | 1 | pass |  |
| 2026-12-19 | `4e40a3aa` (issue-vetted-writes) | `gpt-6.2-sol` | 2 | pass | Fixed protected Codex eval entry point; isolated cwd; read-only child; shell, apps, browser and plugins disabled. |
| 2026-10-16 | `399ab1bc` | `claude-opus-5-5` | 10 | pass |  |
