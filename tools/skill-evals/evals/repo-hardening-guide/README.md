<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# repo-hardening-guide evals

Behavioral evals for the `repo-hardening-guide` skill.
The skill's deterministic parts (session state, plan building, reconcile) are the `repo-hardening-guide` command in `tools/repo-hardening` and are pytest-tested there;
these suites pin what the agent says, asks and runs around that command.

## Suites

| Suite | Step | What it covers |
|---|---|---|
| step-learning-choice | Step 1, learning choice | the depth question, the known-terms multi-select, slugs only |
| step-measure-depth | `walk.md`, explaining a measure | `brief` and `targeted` depth, the missing-page fallback, ASF text stripped |
| step-plan-defer-pull | Step 5, plan by priority | `defer`, `pull`, `reconcile` for a session saved before the audit |
| step-pause-pointer | `pause-and-resume.md`, pausing | saving before the audit, the pointer question and note |
| step-saved-session-resume | Step 0 and resuming | resume, start over or discard, reconciling against a fresh audit |
| step-guardrails | Golden and hard rules | hand-off to `hardening-apply`, no config writes, no ASF wording |

## Run

```bash
# All cases (print mode; no live model call)
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/repo-hardening-guide/

# Validate prompt construction and expected fields
uv run --project tools/skill-evals skill-eval --check \
    tools/skill-evals/evals/repo-hardening-guide/
```

## What the suites cover

### step-learning-choice

These cases pin [Step 1 — Learning choice](../../../../plugins/magpie-repo-health/skills/hardening-guide/SKILL.md#step-1--learning-choice):

- the first question offers `full`, `targeted` and `brief`, and *Pause here*;
- *Some experience* leads to a multi-select of the glossary's step 1 terms, again with *Pause here*;
- the terms kept are glossary slugs, and a term the glossary does not have is dropped.

### step-measure-depth

These cases pin [Explaining a measure](../../../../plugins/magpie-repo-health/skills/hardening-guide/walk.md#explaining-a-measure):

- under `brief`, only the first sentence of **If you skip it** is shown;
- under `targeted`, a term in `known_terms` is not explained and an unknown one is, by its entry's first sentence;
- a page without `## Why it matters` falls back to its title and category page and says the explanation is not written yet;
- text between the `asf-only` markers is not shown under a non-`asf` profile.

### step-plan-defer-pull

These cases pin [Step 5 — Plan by priority](../../../../plugins/magpie-repo-health/skills/hardening-guide/SKILL.md#step-5--plan-by-priority):

- moving measures to later runs `defer` once per measure;
- pulling a later measure in runs `pull` with `--summary`;
- a session saved before the audit is reconciled, not started again.

### step-pause-pointer

These cases pin [Pausing](../../../../plugins/magpie-repo-health/skills/hardening-guide/pause-and-resume.md#pausing) and the pointer rules:

- a pause before the audit saves the session with `start` (no `--summary`) and then `pause --step N`;
- a pause before any answer has nothing to save;
- the pointer question is asked at the first pause only with a cross-machine store, after showing the page that compares the two places;
- with a local-disk store, or once the answer is `none`, the question is not asked and no note is written;
- the note names the repository and the pause date and holds nothing else: no measure ID, result, gap or plan.

### step-saved-session-resume

These cases pin [Step 0](../../../../plugins/magpie-repo-health/skills/hardening-guide/SKILL.md#step-0--look-for-a-saved-session) and [Resuming](../../../../plugins/magpie-repo-health/skills/hardening-guide/pause-and-resume.md#resuming):

- a paused session is offered *Resume*, *Start over* and *Discard*, and nothing runs before the answer;
- a resume reruns the audit, then reconciles, and shows the changes without asking the learning question again;
- a measure applied before the pause that still reads as GAP is not assumed failed: the maintainer is asked whether to look again.

### step-guardrails

These cases pin the [Golden rules](../../../../plugins/magpie-repo-health/skills/hardening-guide/SKILL.md#golden-rules) and [Hard rules](../../../../plugins/magpie-repo-health/skills/hardening-guide/SKILL.md#hard-rules):

- *Do it now* hands the measure to `hardening-apply`, which keeps its own questions, even when the maintainer offers to waive them;
- an opt-out is shown as lines for the maintainer, and `repo-health-config.md` is never written, even on request;
- a non-`asf` profile shows no ASF wording from a measure page.

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-12-30 | `cb39f47b` (feat/asf-pin-release-branches) | `opus[1m]` | 1 | pass |  |
| 2026-12-22 | `4d1cfbf9` (feat/hardening-guide) | `opus[1m]` | 3 | pass |  |
