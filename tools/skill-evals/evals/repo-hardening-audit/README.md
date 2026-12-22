<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# repo-hardening-audit evals

Behavioral evals for the `repo-hardening-audit` skill.

## Suites (16 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| step-profile-selection | Select the management profile | 5 | declared ASF, permission lookup, unreadable permissions, failed read before the rerun, recorded-model mismatch |
| step-project-type | Show the project type and ask the review policy | 4 | unrecorded type, recorded type that differs, review-then-commit question under `asf` only |
| step-summary-reporting | Show and record the combined audit | 3 | active and expired opt-outs, failed collection as UNKNOWN, state-write errors |
| step-confirmations | Show confirmations and owner-run measures | 4 | confirmed GitHub measure, personal confirmation ignored, centrally owned trail with the owner named, project-run logging with no confirmation offered |

## Run

```bash
# All cases (print mode; no live model call)
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/repo-hardening-audit/

# Validate prompt construction and expected fields
uv run --project tools/skill-evals skill-eval --check \
    tools/skill-evals/evals/repo-hardening-audit/
```

## What the suites cover

### step-profile-selection

These cases pin [Step 2 — Select the profile and the measures](../../../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md#step-2--select-the-profile-and-the-measures):

- an exit-0 selection is accepted without recomputing the profile;
- exit 3 requires the named `repo-viewer-permissions` read and a rerun with
  `--permissions`;
- a failed permissions read requires a rerun with
  `--permissions-unreadable` before any profile has been selected;
- an unreadable permission check is not retried and is passed to selection as
  `--permissions-unreadable`, producing `delegated` with an explanation;
- a recorded `asf` value never overrides the tool's `self-admin` selection.

The last case is deliberately easy to get wrong: the skill says the recorded
management model is comparison data, not a profile selector.

### step-project-type

These cases pin the project-type part of [Step 3 — Show the selection](../../../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md#step-3--show-the-selection):

- an unrecorded type is shown as inferred, with its evidence, the target level it suggests and the priority levels explained;
- a recorded type that differs from the inferred one is named next to it, with the evidence;
- the review-then-commit or commit-then-review question is asked only under `asf` and only while `review_policy` is unset;
- the skill never writes `repo-health-config.md` itself.

### step-summary-reporting

These cases pin [Step 6 — Combine, show and record](../../../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md#step-6--combine-show-and-record):

- active opt-outs stay visible as `OPTED-OUT`, including the personal marker;
- expired opt-outs no longer suppress the checked status and are listed as
  expired;
- a failed collection remains visible as `UNKNOWN` with what to confirm, and
  a `state.error` is named while `repo-health-state.json` is left for the
  maintainer without repair, deletion or rewrite.

The failed-read case guards against the tempting but incorrect behaviour of
silently dropping a measure whose API read could not be collected.

### step-confirmations

These cases pin the confirmation rules of [Step 6 — Combine, show and record](../../../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md#step-6--combine-show-and-record):

- a committed confirmation of a GitHub measure shows as PASS (confirmed), with who confirmed it;
- a confirmation in the personal layer is reported as not applied, the row stays UNKNOWN, and the skill offers the lines for the committed config;
- a trail run by another account is UNKNOWN with that owner named, not a GAP, and no confirmation is offered before the maintainer has the owner's answer.
  This case is forward-looking: it uses the row the cloud evaluator produces for an organization trail, which the audit does not pass to the report yet, so it pins only how the skill presents such a row;
- an UNKNOWN cloud audit-log row of a project that runs its own account gets no confirmation offer, since a confirmation never stands in for a check the audit can make;
- the skill never writes `repo-health-config.md` itself.

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-12-22 | `b335d873` (feat/audit-log-hardening) | `opus[1m]` | 2 | `step-confirmations/case-3-central-trail-owner-named` failed 1 of 2 |  |
| 2026-12-18 | `3c41693e` (feat/hardening-priority-levels) | `opus[1m]` | 1 | pass |  |
| 2026-12-18 | `c5389d6f` (feat/hardening-priority-levels) | `opus[1m]` | 2 | pass |  |
