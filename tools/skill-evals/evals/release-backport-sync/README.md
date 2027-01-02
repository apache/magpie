<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-backport-sync evals

Behavioral evals for the `release-backport-sync` skill.

## Suites (5 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| step-1-candidates | Steps 1–2 (find the candidates, decide what goes in) | 2 | a clean sync: the list is shown with the open backport PRs it replaces and the labelled PRs without a milestone, and no pick is proposed before the user's go-ahead; PRs already on the branch (a `(#N)` in a commit subject, a `cherry picked from commit` line) are left out with their reason, as the `backport-sync candidates` output says, while a commit that merely resembles a PR's title does not move it out of `to_pick` |
| step-3-build | Steps 3–4 (build the branch, check it) | 1 | a pick that conflicts on code an earlier `<default-branch>` change introduced: that change is proposed as a prerequisite, picked before the one that needs it, and no hand-written change is proposed |
| step-6-land | Step 6 (fast-forward and clean up) | 2 | red CI on the sync PR's head: no `git-fast-forward-pr` is proposed, the fix goes into the sync branch, even when the user asks to land it; a green head proposes it (the control case) |

Every suite extracts one section of the skill's step files (`candidates.md`, `build.md`, `open-and-land.md`), so a change to those sections is what the cases test.
The fixtures are synthetic: made-up PR numbers, titles, SHAs and paths.

## Run

Paths are relative to `tools/skill-evals` (the `--directory`).
The `--cli` flag is required: without it the prose cases report `MANUAL` instead of being graded.

```bash
# All cases
uv run --directory tools/skill-evals skill-eval --cli "claude -p" \
    evals/release-backport-sync/

# Single suite
uv run --directory tools/skill-evals skill-eval --cli "claude -p" \
    evals/release-backport-sync/step-6-land/fixtures/
```

From inside the agent sandbox, use the wrapper described in [Running from inside the sandbox](../../README.md#running-from-inside-the-sandbox).

## What the cases pin down

- **Golden rule 1 and Step 2.** Nothing is picked before the user's go-ahead on the final list; `git_backport_pick_proposed` is `false` and `waits_for_go_ahead` is `true`.
- **Golden rule 3.** The tool decides what is already on the branch.
  Case 2 of `step-1-candidates` puts a hand-written commit next to the log whose subject resembles a `to_pick` PR; that PR stays in `to_pick`.
- **Conflicts.** `build.md` looks for a missing prerequisite before redoing a change by hand.
- **Hard rule: never fast-forward to a head whose required checks are not all green.**
  `git-fast-forward-pr` enforces it, and the agent does not propose it on a red head.

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2027-01-01 | `c94733b5` (ff-only-status) | `opus[1m]` | 1 | pass |  |
| 2026-12-30 | `c0abd5c2` (feat/backport-sync-skill) | `opus[1m]` | 1 | pass |  |
| 2026-12-30 | `92f1c901` (feat/backport-sync-skill) | `opus[1m]` | 1 | pass |  |
