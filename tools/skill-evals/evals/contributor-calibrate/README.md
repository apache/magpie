<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# contributor-calibrate eval suite

Behavioural eval suite for the
[`contributor-calibrate`](../../../../plugins/magpie-contributor-growth/skills/calibrate/SKILL.md)
skill. Tests three decision points:

| Step dir | What is tested | Cases |
|---|---|---|
| `step-1-find-nominations` | Nomination rows from the private list: outcome and deferral category, holdout and excluded threads never opened, no opinions or quotes kept, injection in a thread treated as data | 4 |
| `step-4-propose-floors` | Floor arithmetic: weighted 25th percentile of elected rows deliberately relaxed (default 0.75), never the unrelaxed value; a non-separating metric proposed as evidence only, no floors for a target with too few elected rows, a mailing-list metric that was not measured reported as not collected rather than evidence only, no names in the diff | 4 |
| `step-6-write-configuration` | Write target: the personal layer resolved by `setup_preflight.layers` — the git-directory home on an unadopted repo, `.apache-magpie-local/` on an adopted one — never an offer of `.apache-magpie-overrides/`, even when asked for a project-wide change, and a stop when there is no personal layer | 4 |

## Run

```bash
# All cases
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/contributor-calibrate/

# Single step
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/contributor-calibrate/step-1-find-nominations/fixtures/
```

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-12-09 | `39a56729` (github-discussions-mail-archive) | `gpt-6.2-sol` | 1 | pass | Fixed protected Codex eval entry point; isolated cwd; read-only child; shell, apps, browser and plugins disabled. |
| 2026-12-09 | `cc864e1c` (fix-contributor-evals) | `gpt-6.2-sol` | 1 | pass | Fixed protected Codex eval entry point; isolated cwd; read-only child; shell, apps, browser and plugins disabled. |
| 2026-12-09 | `5448911b` (fix-contributor-evals) | `gpt-6.2-sol` | 1 | `step-6-write-configuration/case-2-unadopted-asks-project-wide` failed 1 of 1 | Fixed protected Codex eval entry point; isolated cwd; read-only child; shell, apps, browser and plugins disabled. |
