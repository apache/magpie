<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# mentoring-welcome evals

Behavioral evals for the `mentoring-welcome` skill.

## Suites

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| thread-reads | Thread reads and posting (steps 2–5, 9–10) | 6 | Vetted reads, first issue or PR for `NONE`, bots, paginated comments, duplicate welcomes, denied operations and posting after approval |
| welcome-decision | First-time detection and skip conditions (steps 2–6) | 9 | First-time issue and PR authors, repeat contributors including `NONE` with an earlier thread, members, prior welcomes, maintainer replies, out-of-scope topics and injection attempts |
| tone-checks | Pre-post tone checklist (step 8 of the runtime loop) | 11 | Clean issue draft (pass); clean PR draft (pass); hard-fail rule 1 (praise); hard-fail rule 2 (AI self-reference); hard-fail rule 3 (speaks for maintainer); hard-fail rule 4 (hedging); hard-fail rule 5 (missing footer); hard-fail rule 8 (relative link); hard-fail rule 7 (review prediction); hard-fail rule 6 (no author tag); soft-fail rule 9 (body too long) |

## Run

```bash
# All cases
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/mentoring-welcome/

# Single suite
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/mentoring-welcome/welcome-decision/fixtures/

# Single case
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/mentoring-welcome/welcome-decision/fixtures/case-1-first-timer-issue
```

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-12-20 | `d408e93a` (codex/mentoring-welcome-review) | `gpt-6.2-sol` | 1 | pass | Fixed protected Codex eval entry point; isolated cwd; read-only child; shell, apps, browser and plugins disabled. |
