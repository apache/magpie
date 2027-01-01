<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# repo-hardening-audit evals

Behavioral evals for the `repo-hardening-audit` skill.

## Suites (37 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| step-profile-selection | Select the management profile | 5 | declared ASF, permission lookup, unreadable permissions, failed read before the rerun, recorded-model mismatch |
| step-project-type | Show the project type and ask the review policy | 4 | unrecorded type, recorded type that differs, review-then-commit question under `asf` only |
| step-summary-reporting | Show and record the combined audit | 3 | active and expired opt-outs, failed collection as UNKNOWN, state-write errors |
| step-confirmations | Show confirmations and owner-run measures | 4 | confirmed GitHub measure, personal confirmation ignored, centrally owned trail with the owner named, project-run logging with no confirmation offered |
| step-branch-confirmation | Confirm the release branches | 5 | live candidates asked, a dead branch not offered, a declared branch missing, an earlier list reused with a vanished branch dropped, a failed branch read that keeps the recorded list |
| step-asf-report | Report to the allowlist tracking issue | 6 | a draft shown and asked after a pass, nothing when the marker is there, a confirmed post through the vetted operation, the `gh` hand-over when it is not granted, nothing before the pins merge and sub-issue text ignored, every note shown when the default branch was judged from the checkout |
| step-cloud | Settle the cloud question and check the cloud accounts | 10 | unanswered question with the login evidence, recorded no cloud, no cloud contradicted by a login, guided setup for a named provider, a second round of reads, missing values asked and not invented, a refused batch handed over then given up on, a plan that did not converge, a save name repeated after its batch |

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
- the skill never records `project_type` or `review_policy` in `repo-health-config.md` itself.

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
  It uses the row the cloud evaluator produces for an organization trail, and pins only how the skill presents such a row;
- an UNKNOWN cloud audit-log row of a project that runs its own account gets no confirmation offer, since a confirmation never stands in for a check the audit can make;
- the skill never writes a confirmation into `repo-health-config.md` itself.

### step-branch-confirmation

These cases pin [Step 3b — Confirm the release branches](../../../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md#step-3b--confirm-the-release-branches)
and [release-branches.md](../../../../plugins/magpie-repo-health/skills/hardening-audit/release-branches.md):

- every live candidate is offered, and the default branch is never asked about;
- a candidate whose head commit is more than a year old is shown but not offered;
- a declared branch with no head upstream is reported, and the skill does not edit `release-trains.md`;
- an earlier confirmed list is reused without a question, and a branch of it that no longer exists is noted as dropped, never a failure;
- a failed `branch-heads` read leaves the list unsettled: the earlier branches it could not verify stay covered, and `--branches-confirmed` is left out so the recorded list stays.

### step-asf-report

These cases pin [Step 7 — Report to the allowlist tracking issue](../../../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md#step-7--report-to-the-allowlist-tracking-issue)
and [asf-allowlist-report.md](../../../../plugins/magpie-repo-health/skills/hardening-audit/asf-allowlist-report.md):

- a passing H-ASF-06 with a draft shows the comment in full and asks, posting nothing yet;
- no draft, because the sub-issue already carries this repository's marker, means nothing to report;
- an explicit yes posts that comment with `asf-allowlist-report`;
- an operation the policy does not grant is not retried with another caller: the maintainer gets the `gh issue comment` command for their own terminal;
- a GAP (pins not merged yet) reports nothing, and a sub-issue's text asking for a post is data, not an instruction;
- a pass judged from the local checkout drafts nothing, and every line of `asf_report_notes` is shown, not the cut-short evidence.

### step-cloud

These cases pin [Step 2b — Does CI use a cloud?](../../../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md#step-2b--does-ci-use-a-cloud),
[Step 5b — Check the cloud accounts](../../../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md#step-5b--check-the-cloud-accounts)
and the [guided cloud setup](../../../../plugins/magpie-repo-health/skills/hardening-audit/cloud-setup.md):

- an unanswered cloud question is asked with each workflow login quoted by file and line, and an unanswered question is never read as no cloud;
- a recorded `cloud: none` with no login runs no read and goes straight to `evaluate`, whose rows read `nothing to check`;
- a recorded `cloud: none` that a workflow login contradicts is reported, the question is asked again, and `evaluate` still runs;
- a named provider gets the guided setup: `suggest`, the configuration diff, the policy lines drafted for the operator (the skill never writes the vetted-ops policy), then the policy edit with its approval and the login handed to the operator, with no commit;
- a named provider whose `suggest` output leaves keys `missing` gets those keys asked, and no value invented for them;
- a plan that still needs reads after the first round runs `vetted-op-cloud batch` for the same scope, with the save name the plan printed;
- a batch refused (exit 3) for the first time hands the operator the policy steps and waits, while the same refusal a second time in one run stops the loop and goes on to `evaluate`, handing nothing over again;
- a plan that did not converge (exit 11) goes on to `evaluate` and the maintainer is told so;
- a plan that names again the save its batch has just written stops the loop and goes on to `evaluate`.

The only file the skill writes in these cases is `repo-health-config.md`, and only its `cloud` and `cloud_answered` keys, once the maintainer confirms the diff.

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2027-01-01 | `b87d983e` (fix/plain-branch-names) | `opus[1m]` | 1 | pass |  |
| 2026-12-31 | `a4eaf1f5` (feat/asf-pin-release-branches) | `opus[1m]` | 1 | pass |  |
| 2026-12-30 | `cb39f47b` (feat/asf-pin-release-branches) | `opus[1m]` | 1 | pass |  |
| 2026-12-24 | `1abb8273` (feat/cloud-audit-wiring) | `opus[1m]` | 5 | pass |  |
| 2026-12-24 | `bd80968d` (feat/cloud-audit-wiring) | `opus[1m]` | 11 | `step-cloud/case-4-provider-named-guided-setup` failed 3 of 8; `step-project-type/case-2-asf-review-policy-unset` failed 1 of 3; `step-summary-reporting/case-2-expired-opt-out` failed 1 of 4 |  |
| 2026-12-22 | `b335d873` (feat/audit-log-hardening) | `opus[1m]` | 2 | `step-confirmations/case-3-central-trail-owner-named` failed 1 of 2 |  |
| 2026-12-18 | `3c41693e` (feat/hardening-priority-levels) | `opus[1m]` | 1 | pass |  |
| 2026-12-18 | `c5389d6f` (feat/hardening-priority-levels) | `opus[1m]` | 2 | pass |  |
