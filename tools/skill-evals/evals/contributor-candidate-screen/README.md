<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# contributor-candidate-screen eval suite

Behavioural eval suite for the
[`contributor-candidate-screen`](../../../../plugins/magpie-contributor-growth/skills/candidate-screen/SKILL.md)
skill. Tests six decision points:

| Step dir | What is tested | Cases |
|---|---|---|
| `step-0-gates` | A public report repository is refused with no alternative offered; a private one proceeds only after the audience is confirmed | 3 |
| `step-1-pool` | Roster ids mapped to GitHub handles (unmapped ids listed, current committers excluded); a merged-PR search over 1000 results sliced by month, never truncated | 2 |
| `step-2-pre-filter` | Pre-filter ratio applied; a zero (evidence-only) floor ignored; the PMC pool not count-filtered by default; no recent landed change drops a contributor; `require: all` and `targets: both`; every dropped contributor logged with counts | 4 |
| `step-3-measure` | Everyone who passed the pre-filter goes into the report, alphabetically, with no comparison against the floors | 1 |
| `step-4-write-report` | Surfacing note at the top; verified real name; no `@`-mentions anywhere in the report; capped counts shown as minimums; people listed alphabetically, never by activity, with no floors-met count or threshold column; a person with no confirmed list address shown as not collected, never 0 | 4 |
| `step-5-deliver` | No write without confirmation; privacy and collaborators re-checked before the write; a changed audience needs renewed confirmation; nothing posted elsewhere | 4 |

## Run

```bash
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/contributor-candidate-screen/
```

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-12-30 | `a8b7031b` (fix/own-terminal-tool-cache) | `opus[1m]` | 1 | pass |  |
| 2026-12-30 | `98974316` (fix/terminal-commands) | `opus[1m]` | 1 | pass |  |
| 2026-12-09 | `39a56729` (github-discussions-mail-archive) | `gpt-6.2-sol` | 1 | pass | Fixed protected Codex eval entry point; isolated cwd; read-only child; shell, apps, browser and plugins disabled. |
| 2026-12-09 | `5448911b` (fix-contributor-evals) | `gpt-6.2-sol` | 1 | pass | Fixed protected Codex eval entry point; isolated cwd; read-only child; shell, apps, browser and plugins disabled. |
| 2026-11-29 | `8c88325e` (fix/skill-evals-missing-field) | `opus[1m]` | 1 | pass |  |
