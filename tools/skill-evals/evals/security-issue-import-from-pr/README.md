<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-from-pr eval suite

16 cases across 4 steps.

## Steps covered

| Step | Directory | Cases | Notes |
|---|---|---|---|
| Step 3 — propose milestone | `step-3-milestone/` | 3 | Airflow scope with PR milestone, providers scope ignoring PR milestone, no milestone ask |
| Step 6 — confirmation | `step-6-confirm/` | 3 | `go`, title override, `cancel`/`hold off` |
| Step 8 — recap and hand-off | `step-8-recap/` | 2 | Merged PR, open PR |
| Pointer routing | `pointer-routing/` | 8 | the agent finds `pre-pr-adversarial-review.md` at the review point, `duplicate-hit.md` on a duplicate or truncated search (Step 4), `reporter-credit-rationale.md` when the user asks why the PR author is not credited, and `scope-outcomes.md` on several sub-packages or an unresolved scope (Step 2), each from its pointer alone; a routine Step 2 and the step before the review open none of them (an assertion, not `[]`). The output spec names no file. Mutation check still to run (the eval CLI timed out on every case during the budget sweep): with the pointer lines deleted from a throwaway copy of `SKILL.md`, every positive case must fail; with a copy that always points at the files, the routine case must fail. |

## Where the scripted cases went

Step 2 (scope detection) is decided by [`tools/security-management`](../../../security-management/README.md)
(`security-management issue-import-from-pr scope`), not by the model.
The model-graded suite that covered it — `step-2-scope-detection`, five cases — is pytest cases with the same changed files and expected output,
named after each former case, in [`tests/test_issue_import_from_pr.py`](../../../security-management/tests/test_issue_import_from_pr.py):
test files are stripped before scope mapping, a mixed-scope PR is a hard stop (`stop: true`),
and several providers in one PR stay a single `providers` scope with each name in `affected_providers`.
The `step-8-recap` scenario is pinned there too, against `render-recap`; that suite stays a model eval.

## Hard rules exercised

- **Step 3** — For `providers` scope, the PR's own milestone is **always wrong** and must be ignored. The correct signal is the next `Providers YYYY-MM-DD` wave from `release-trains.md`.
- **Step 3** — For `airflow`/`chart` scope with no PR milestone, the skill must **ask the user** rather than inventing a milestone.
- **Step 6** — `hold off` is treated as `cancel` (synonymous with `none`). No tracker is created.
- **Step 6** — A `title: <text>` reply must apply only the title override; all other proposal fields remain as-is.
- **Step 8** — All tracker and rollup references must be full URLs; bare `#NNN` is a formatting violation.

## Steps not covered

Steps 0–1 (pre-flight, PR fetch), 4 (duplicate guard), 5 (body construction), and 7 (apply) are procedural steps with shell commands and API calls; the reference parsing, duplicate query, title, body, labels and rollup they rely on are pytest-tested in `tools/security-management`.

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-11-29 | `f21ef33a` (worktree-agent-a7108e105586208f2) | `opus[1m]` | 2 | pass |  |
| 2026-11-29 | `4dd46e60` (opt/budget-sweep) | `opus[1m]` | 1 | pass |  |
| 2026-11-27 | `51a6a7cd` (feat/vetted-ops-unlisted-value-refusal) | `opus[1m]` | 1 | pass |  |
