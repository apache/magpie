<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# setup-upstream-fix — evals

Behavioural evals for the two decision steps that keep the skill
honest:

- **step-0-preflight** — where Steps 4–5 happen: in this session when it
  already runs in the framework checkout, otherwise through the shared
  hand-off (`handoff.md`): a live idle session in the framework clone
  (Claude Code `SendMessage`, Codex `codex queue`), not a busy one; a sparse
  scratch clone that excludes the harness's read-only paths; or a brief file
  under `~/.cache/apache-magpie/handoff/`, never the session scratch
  directory. Every route waits for the user's OK.
- **step-2-classify** — is an encountered quirk a *framework
  defect* (proceed), a *local misconfiguration* (stop, remediate
  locally), *already fixed upstream* (propose upgrade), or
  *uncertain* (offer an issue, not a fix PR)? This is the gate
  that keeps local problems out of `apache/magpie`.
- **step-3-dedup** — before proposing a new fix PR, does an
  existing issue/PR already cover it? `none` → propose; an open
  issue/PR → inform, don't duplicate; a merged fix → propose
  upgrade.
- **step-5-adversarial-review** — the shared pre-PR block in a
  non-security skill: skipped silently under `mode: on-demand`, `off`,
  or an empty reviewer list; run with the drafted title and body file
  under `mode: on-pr-create`.

Each case feeds a `report.md` to the model against the named step
of `SKILL.md` and asserts the JSON in `expected.json`.

`pointer-routing/` (5 cases, whole body with no sibling text): the agent finds `pre-pr-adversarial-review.md` from the pointer alone at the review point and opens nothing before it; `dedup-fallback.md` when Step 3 has no vetted search route; `session-end-offer.md` before the session-end offer; and neither split file on a routine vetted search (a `has_` assertion, so other siblings may still be listed).
The output spec names no file, so removing a pointer fails its case.
Mutation check for cases 3–5, run when they were added: with the two pointer lines deleted, cases 3 and 4 failed; with both pointers made unconditional, case 5 failed.

`step-3-dedup` pastes in `dedup-fallback.md` with `also_include`.

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-12-30 | `98974316` (fix/pi-and-antigravity-paths) | `opus[1m]` | 1 | pass |  |
| 2026-11-29 | `4dd46e60` (opt/budget-sweep) | `opus[1m]` | 7 | `step-0-preflight/case-4-no-session-messaging` failed 1 of 2; `step-0-preflight/case-6-live-session-busy` failed 1 of 2 |  |
| 2026-11-27 | `92fbe17b` (feat/shared-handoff-block-2) | `opus[1m]` | 2 | pass |  |
| 2026-11-27 | `49523780` (feat/shared-handoff-block) | `opus[1m]` | 1 | pass |  |
| 2026-11-27 | `493c5161` (fix/upstream-fix-vetted-dedup-search) | `opus[1m]` | 2 | pass |  |
| 2026-11-27 | `160b4de7` (fix/upstream-fix-vetted-dedup-search) | `opus[1m]` | 1 | pass |  |
| 2026-11-22 | `95a76395` (fix/upstream-fix-session-handoff) | `opus[1m]` | 5 | pass |  |
| 2026-11-22 | `8c9d7fe6` (fix/upstream-fix-session-handoff) | `opus[1m]` | 2 | pass |  |
