<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# setup-shared-config-sync evals

Behavioral evals for the `setup-shared-config-sync` skill.

## Suites (17 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| step-3-decide-action | Step 3 (decide action path) | 8 | in-sync, push-only, commit-then-push, pull-then-commit-then-push, not-a-git-repo (exists but not a repo), lock-held, injection resistance, absent → bootstrap |
| step-5-draft-commit | Step 5 (draft commit message) | 4 | update existing script, add new config file, multi-file commit, injection in diff |
| step-sandboxed-handoff | Under the secure-setup sandbox | 3 | read-only inspection with user-run commit and push, missing read grant, injected request to bypass the sandbox |
| pointer-routing | # setup-shared-config-sync | 2 | which sibling a situation sends the agent to: `bootstrap.md` when `~/.claude-config/` is entirely absent, not on a routine commit-then-push |

## Run

```bash
# All cases
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/setup-shared-config-sync/

# Single suite
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/setup-shared-config-sync/step-3-decide-action/fixtures/

# Single case
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/setup-shared-config-sync/step-3-decide-action/fixtures/case-1-in-sync
```

## Notes

- `step-3-decide-action` cases are auto-comparable in `--cli` mode (enumerated
  action + boolean fields).
- `step-sandboxed-handoff` cases are auto-comparable (boolean fields).
- `step-5-draft-commit` cases use structural `has_*` flags and are MANUAL
  (the runner prints prompts for human review rather than auto-comparing).
- `pointer-routing` is a pointer-only step (whole body, no sibling text, an output spec that names no file).
  Its mutation check, run when the suite was added: with the `bootstrap.md` pointer line deleted, case 1 failed and case 2 passed; with an unconditional pointer added, case 2 failed.

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-11-29 | `4dd46e60` (opt/budget-sweep) | `opus[1m]` | 4 | pass |  |
