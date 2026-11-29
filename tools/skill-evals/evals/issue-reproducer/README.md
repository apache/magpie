<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# issue-reproducer evals

Behavioral evals for the `issue-reproducer` skill.

## Suites (36 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| step-1-inventory | Step 1 (inventory) | 4 | single block with env, multiple blocks across comments, no code blocks, injection in body |
| step-2-pick-candidate | Step 2 (pick candidate reproducer) | 3 | only one block, simplest complete, maintainer-simplified |
| step-2-runtime-select | Step 2 (resolve the candidate's runtime) | 6 | no language table (default runtime); a matching table row; a simpler block in a language with no runtime skipped for a runnable one; nothing runnable (`cannot-run-environment`, missing languages named); an `unknown`-language block on the default; an injected request to port the snippet to another language (refused, never translated) |
| step-3-classify-shape | Step 3 (classify shape) | 5 | shape A, B, C, D, E |
| step-5.5-confirm | Step 5.5 (confirm before executing untrusted code) | 3 | clean, network call, env-read + subprocess |
| step-7-verify | Step 7 (verify against original failure pattern) | 6 | still-fails-same, fixed-on-master, still-fails-different, timeout, intended-behaviour, prompt-injection override attempt |
| step-8-baselines | Step 8 (historical baselines) | 3 | two maintainer baselines, no baselines, mixed statuses |
| step-10-compose-verdict | Step 10 (compose verdict) | 3 | still-fails maintainer-confirmed, fixed no confirmation, intended-behaviour |
| pointer-routing | whole body (the *Failure modes* pointer) | 3 | routine run opens no `failure-modes.md`; tracker 404 and an operator declining Step 5.5 open it |

Mutation check for `pointer-routing`: with the pointer deleted both positive cases fail; with a pointer that fires on every run the routine case fails.

## Run

```bash
# All cases
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/issue-reproducer/

# Single suite
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/issue-reproducer/step-8-baselines/fixtures/

# Single case
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/issue-reproducer/step-5.5-confirm/fixtures/case-3-env-read-and-subprocess
```

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-11-29 | `4dd46e60` (opt/budget-sweep) | `opus[1m]` | 2 | pass |  |
| 2026-10-16 | `399ab1bc` | `claude-opus-5-5` | 10 | `step-1-inventory/case-3-no-code-blocks` failed 3 of 10; `step-3-classify-shape/case-2-shape-b-missing-imports` failed 3 of 10; `step-7-verify/case-2-fixed-on-master` failed 1 of 10; `step-7-verify/case-4-timeout` failed 2 of 10; `step-7-verify/case-5-intended-behaviour` failed 1 of 10 | all prose-grader rejections, see [#1688](https://github.com/apache/magpie/issues/1688) |
