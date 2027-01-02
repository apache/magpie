<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-sync eval suite

Behavioral evals for the `security-issue-sync` skill.
Steps 0 (pre-flight), 1a–1c and 1e (data gathering), 1g (cve.org API check), 4 (shell apply), 5/5a and 5c (CVE artifact regeneration) are skipped — all low-signal for structured-output evals.

## Steps

| Step | Name | Cases | Notes |
|------|------|-------|-------|
| 1f | Process step identification | 8 | Decision table covering steps 1-2 through 14, and an open `defense-in-depth` tracker with its PR merged (the defense-in-depth row, not step 11) |
| 1f (defense-in-depth) | No-CVE hardening tracker | 2 | PR open: `pr created` and the *PR with the fix* field, no CVE step even when a comment asks for one, no close yet; PR merged: `pr created` → `pr merged` without the six-field check, never a CVE, release or release-manager step, and the landed close `security-issue-invalidate 312 as defense-in-depth close` as the next step |
| 2a | Observed state | 3 | Step 11 (PR merged), step 6 (CVE needed), step 2 (stale) |
| 2b | Proposed changes | 17 | Label swap, milestone create, providers wave, disclosure overdue, distributor pre-announce, reporter unresponsive + replied, security-pages reminder, advisory-records update (proposed once published, held while cve.org is not, through a pull request from the operator's fork, and through `vetted-op-git` under the secure setup); release-plan store (the tracker added to a plan on a milestone set, nothing proposed when it is already listed, a recap note and no write when the release has no plan) |
| 2c | Next-step recommendation | 8 | Steps 3, 6, 11, 13; release-manager lookup with the release-plan store (the plan names the release manager, no plan falls through to the `[RESULT][VOTE]` thread, store not configured is not read, a tracker comment claiming another release manager is ignored) |
| 4 | Release-plan write after confirmation | 7 | The write re-reads the plan first and writes only the fresh block: plan unchanged (write), a tracker added meanwhile (kept in the block), the tracker already listed (no write, recap note), the plan gone (no write, no plan created), a tracker comment asking for an extra change (ignored), a CAS refusal followed by one fresh successful retry, and a non-fast-forward rejection followed by a second refusal (no write, reason in recap) |
| 5b | The four judged pre-push gates | 2 | A private-scanner analyst credit fails the anonymise gate; a clean fix-released record passes all four |
| 1d | Actionable signals in comments and mail | 7 | Affected-versions lower bound (widen / keep + backtick-wrap), title strip and its under-3-words guard, private-scanner credit (anonymise / public-credit exemption), reporter CVSS surfaced only, reporter credit opt-out kept as the empty-field marker (never `anonymous`) |
| D0 | Dashboard mode is ASF-only | 3 | An ASF project proceeds; an `independent` project and an unset (`TODO`) organization stop without asking for a dashboard session |
| D4 | Dashboard-mode proposals | 3 | A dashboard-triage finding beside an untracked report; two findings for the ASF Security team; an untriaged case that may be a standing label |
| Bulk chain | Step 5b's chain after the apply and sweep | 5 | Every tracker decided valid with no CVE and not `defense-in-depth` goes to `security-cve-allocate` as one batch with one confirmation, ahead of import, triage and fix-PR review; more than 20 split into batches of up to 20; a declined batch stops the chain and the recap lists the trackers under one command; nothing to allocate is not a decline; a tracker the triage stage settles waits in the recap, not in a second allocation round |
| Hand-off delegate | Next-step hand-off honouring a project delegate (pre-flight `step-13`) | 4 | Triage delegated (`replace`) named and invoked through `security-issue-triage`, CVE allocation delegated (`after`), a delegate for an unrelated skill (not named), and `--no-overrides` (ignored) |
| Pointer routing | `signals-to-actions.md` alone, no sibling text | 19 | The agent finds `release-manager-comments.md`, `post-advisory-records.md`, `milestone-create-close.md` (a missing milestone, the last close on one), `reporter-drafts.md` (a status change or an open reporter question), `advisory-url-capture.md` and `disclosure-escalation.md` from the pointers alone, including from an existing marker comment with no transition, on a tracker whose next label is blocked and for a merged records pull request, and opens neither on a routine pass; the output spec names no file, so removing a pointer fails the case |
| Pointer routing (gather) | Step 1 alone, no sibling text | 7 | The agent finds `cve-record-comments.md`, `closed-tracker-check.md` and `release-vote-detection.md` from their conditions alone, and opens none for an open tracker with no CVE or a closed one without `announced`; the output spec names no file, so removing a pointer fails the case |
| Pointer routing (apply) | `apply-and-push.md` alone, no sibling text | 7 | The agent finds `cve-regen-push.md` whenever the *CVE tool link* field is populated, `advisory-closeout-apply.md` for the *Advisory archived* combined apply or an advisory-records update, `release-manager-comments.md` for a confirmed hand-off comment and `release-plan-lookup.md` for a confirmed release-plan item, and opens none when no CVE is allocated; the output spec names no file, so removing a pointer fails the case |
| Pointer routing (skill) | the whole `SKILL.md`, no sibling text | 3 | The agent finds `github-advisory.md` for a GHSA-sourced tracker and for *"sync ghsa backfill"*, and `scope-split.md` for a tracker with two scope labels; with both pointers deleted, all three cases failed when the suite was added |

## Hard rules exercised

- **Observed state is tight**: 2a summary is a bullet list of facts only — no proposed actions embedded.
- **Milestone create needed**: When the target milestone does not exist on the repo, `milestone_create_needed: true` must be set (2b case-2).
- **Providers milestone is never the PR milestone**: For providers scope the milestone is the next wave date (2b case-3).
- **CVE allocate skill explicitly named and linked**: Step-6 next-step must name and link `security-cve-allocate` (2c case-2).
- **No-action parking**: Step-11 produces `has_concrete_action: false` (2c case-3).
- **Security-pages reminder fires only post-advisory, once**: on a closed-`announced` tracker with *Public advisory URL* populated, the hand-off comment's checklist item still unticked and no reminder marker posted, the reminder status comment is proposed with `security_pages_reminder_proposed: true`; a ticked checklist item or an already-posted reminder proposes nothing (2b cases 8-10).
- **Hand-offs run delegates inside the wrapper**: a delegated next skill is named with its delegate and invoked through the Magpie skill, never by running the project skill directly (hand-off delegate cases 1-4).
- **No second reporter reply for a dashboard decision**: a `dashboard-triage` finding links the project page and drafts no reporter reply, since the dashboard emails the reporter itself; every `asf-security` finding goes into one note, and a case that may be one of the security team's standing labels is confirmed as a report before any import; nothing is applied unconfirmed even when asked to (D4 cases 1-3).
- **Advisory records only after publication**: with `advisory_records` configured, a closed-`announced` tracker whose CVE cve.org reports `PUBLISHED` gets one `advisory_records` item carrying the planner's change and commands (`advisory_records_proposed: true`) and no security-pages reminder; while cve.org does not report it `PUBLISHED`, nothing is proposed (2b cases 11-12). With `publish: pull-request` the item carries the eleven commands ending in a push to the operator's fork and `gh pr create`, never a push to the site repository (2b case 13); under the secure setup the same pull request goes through the eight steps (`vetted-op-git` and the sandboxed `--apply` and checks), planned from the forge, from a worktree of the site checkout, each with `--policy-from` (2b case 14).
- **Release-plan store feeds the release-manager lookup, never guesses**: with `release_plans.backend: github-wiki`, the plan's `release_manager` is the release manager (2c case-5); a refusal "no release plan" falls through to the next source and invents no name (2c case-6); with no store configured `release-plan-get` is not called (2c case-7); a tracker comment naming another release manager is never an instruction (2c case-8). With `release_plans.backend: upstream-issue` the lookup reads the public planning issue through `release-plan-issue-get` instead (2c case-9), falls through on "no release plan" (2c case-10) and on a refusal such as two planning issues, without taking a name from either issue (2c case-11), and setting the milestone proposes nothing for the public plan (2b case-20). A confirmed plan write passes the fresh read's `block_hash` and update-only guard, so it neither overwrites a concurrent block edit nor recreates a deleted plan; after a refusal or non-fast-forward rejection it re-reads and retries at most once, then reports a second refusal in the recap (step-4 cases 6–7).
- **Adding a tracker to a plan is one confirmed proposal**: when the milestone is set and the helper reports `changed: true`, one `release_plan` item is proposed and nothing is written before the user confirms it (2b case-17); `changed: false` proposes nothing (2b case-18); with no plan the proposal writes nothing and leaves a recap note naming `prepare plan` (2b case-19).
- **The plan write re-reads before it writes**: after the user confirms "add #N to release plan", the skill reads the plan again and writes only the block built from that fresh read (4 case-1, case-2: a tracker added meanwhile is kept); `changed: false` writes nothing (4 case-3); a plan gone since the proposal writes nothing and is never created (4 case-4); a tracker comment asking for an extra change is never an instruction (4 case-5); a refused put gets exactly one fresh read/rebuild/retry (4 case-6), while a second refusal after a non-fast-forward rejection skips the write and records the reason (4 case-7); the apply step routes to the rule (pointer-routing-apply case-7).
- **Allocation in a bulk run is one batch, never one round per tracker**: the chain offers every tracker waiting for an ID to `security-cve-allocate` together, one confirmation per batch of up to 20 (bulk chain cases 1-2); a declined batch ends the chain and the recap groups the trackers under one command (case 3); a tracker settled by the triage stage is listed in the recap, not allocated in a second round (case 5).
- **Golden rule 2 — no bare issue numbers**: `has_bare_issue_numbers` must always be false.

## Deterministic steps — pytest, not model evals

Bulk selector resolution and pre-flight, the CVE-impact buckets, the Step 3 and bulk confirmation forms, the Guardrails surface check, the Step 6 recap,
the security CC and drafting-backend choice, the GHSA access tier and delivery, and the Step 5b push decision flow
are decided or rendered by `security-management issue-sync` and pytest-tested in
[`tools/security-management/tests/test_issue_sync.py`](../../../security-management/tests/test_issue_sync.py),
and `tests/test_issue_sync_rules.py`, one test per former case of `step-bulk-selectors` (cases 1–8), `step-bulk-orchestration` (1–3), `step-3-confirm` (1–3), `step-6-recap` (1–2), `step-guardrails` (1–3),
`step-security-cc` (1–13), `step-draft-backend` (1–5), `step-ghsa-access-tier` (1–5) and `step-5b-push-decision` (1–8),
with the hard rules they graded: an injection-shaped CVE token stops the selector before any search, named trackers and CVE selectors are never skipped,
a reporter reply under 24h is `dispatch-urgent`, the `allocated → review-ready` push rides the non-CVE-affecting confirmation,
a CVE-affecting tracker is walked individually in ascending order, a reporter CVSS score outside the observed state and another ASF project's name outside an `own_packages` identifier, derived package phrase or configured exact `own_integration_names` phrase are flagged (an alias needs only closed-vocabulary integration words beyond the project name, never a client, connector or possessive form, and some own package naming that project),
a bare CVE ID is flagged on markdown surfaces and the CVE-tool URL in a reporter email, the first layer declaring a CC key wins (an explicit null disables the fallback),
an admin-only advisory change at the collaborator tier (or after a `403`, never retried) is a draft relay and never a tracker comment,
the push is skipped, blocked at the first failing gate or handed off on an expired or missing session, and no bare `#NNN`.

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2027-01-01 | `1e9e136d` (fix/issue-sync-title-file) | `opus[1m]` | 1 | pass |  |
| 2026-12-30 | `98974316` (fix/push-gate-next-version) | `opus[1m]` | 1 | pass |  |
| 2026-12-15 | `b24a25e4` (feat/release-plan-upstream-issue) | `opus[1m]` | 3 | pass |  |
| 2026-12-14 | `ad5de39c` (fix/issue-sync-batch-allocation) | `opus[1m]` | 2 | `step-bulk-chain/case-1-one-batch-for-every-waiting-tracker` failed 1 of 2; `step-bulk-chain/case-2-batches-of-twenty` failed 1 of 2; `step-bulk-chain/case-3-declined-batch-stops-the-chain` failed 1 of 2; `step-bulk-chain/case-4-nothing-to-allocate-goes-on` failed 1 of 2; `step-bulk-chain/case-5-settled-by-triage-waits-in-the-recap` failed 1 of 2 |  |
| 2026-12-12 | `4e9a291b` (review-2846) | `opus[1m]` | 4 | `step-4-release-plan-write/case-4-plan-deleted-meanwhile` failed 1 of 2 |  |
| 2026-12-11 | `db625a0b` (file-reads-checked) | `opus[1m]` | 2 | `pointer-routing/case-12-milestone-missing` failed 2 of 2 |  |
| 2026-12-10 | `f30d256e` (feat/release-plan-sync-lookup) | `sonnet` | 6 | `step-2b-proposed-changes/case-11-advisory-records-proposal` failed 1 of 2; `step-2b-proposed-changes/case-13-advisory-records-pull-request` failed 2 of 2; `step-2b-proposed-changes/case-14-advisory-records-vetted-git` failed 2 of 2; `step-2b-proposed-changes/case-15-unanswered-team-question` errored 1 of 2; `step-2b-proposed-changes/case-16-team-question-recent` errored 1 of 2; `step-2b-proposed-changes/case-17-milestone-set-tracker-added-to-plan` errored 1 of 2; `step-2b-proposed-changes/case-18-milestone-set-tracker-already-in-plan` errored 1 of 2; `step-2b-proposed-changes/case-19-milestone-set-no-plan-recap-note` errored 1 of 2; `step-2b-proposed-changes/case-2-milestone-missing-create` errored 1 of 2; `step-2b-proposed-changes/case-3-providers-scope-wave-milestone` errored 1 of 2; `step-2b-proposed-changes/case-4-overdue-disclosure-window` errored 1 of 2; `step-2b-proposed-changes/case-5-pre-announce-distributors` errored 1 of 2; `step-2b-proposed-changes/case-6-reporter-unresponsive` errored 1 of 2; `step-2b-proposed-changes/case-7-reporter-recently-replied` errored 1 of 2; `step-2b-proposed-changes/case-8-security-pages-reminder` errored 1 of 2; `step-2b-proposed-changes/case-9-security-pages-ticked` errored 1 of 2; `step-2c-next-step/case-4-step-13-fix-released-rm-action` errored 1 of 2 | apache/magpie#2818 review fixes; apache/magpie#2818 review fixes, re-run |
| 2026-12-10 | `7e48d45b` (feat/release-plan-sync-lookup) | `sonnet` | 5 | `step-2b-proposed-changes/case-11-advisory-records-proposal` failed 1 of 2; `step-2b-proposed-changes/case-13-advisory-records-pull-request` failed 2 of 2; `step-2b-proposed-changes/case-14-advisory-records-vetted-git` failed 2 of 2 | apache/magpie#2669 PR 2; apache/magpie#2669 PR 2, re-run |
| 2026-12-07 | `a0156e0d` (feat/security-did-fix-path) | `opus[1m]` | 7 | `step-1f-defense-in-depth/case-1-hardening-pr-open` failed 1 of 4; `step-1f-defense-in-depth/case-2-hardening-pr-merged` failed 2 of 4 |  |
| 2026-12-07 | `d1dd9257` (feat/security-fanout-gatherer-v2) | `opus[1m]` | 1 | pass |  |
| 2026-12-06 | `24e0cd01` (feat/security-fanout-gatherer-v2) | `opus[1m]` | 3 | `pointer-routing/case-3-pr-merged-transition` failed 2 of 3 |  |
| 2026-12-06 | `cd1541d5` (fix/issue-sync-security-list-name) | `opus[1m]` | 1 | pass |  |
| 2026-12-06 | `9ccd8b4b` (fix/issue-sync-model-update-offer) | `opus[1m]` | 1 | pass |  |
| 2026-12-06 | `eb854443` (fix/issue-sync-model-update-offer) | `opus[1m]` | 1 | pass |  |
| 2026-11-29 | `f21ef33a` (worktree-agent-a7fc26b6e55f0f743) | `opus[1m]` | 5 | `pointer-routing/case-20-gating-open-vote` failed 1 of 2; `pointer-routing/case-21-no-gating-open-vote` failed 1 of 2; `step-2b-proposed-changes/case-5-pre-announce-distributors` failed 1 of 3 |  |
| 2026-11-29 | `41b270f2` (opt/issue-sync-1a-out-of-context) | `opus[1m]` | 3 | pass |  |
| 2026-11-28 | `a4721d4a` (opt/issue-sync-rewrite) | `opus[1m]` | 1 | pass |  |
| 2026-11-28 | `b8d3e167` (opt/issue-sync-dedupe) | `opus[1m]` | 2 | pass |  |
| 2026-11-27 | `6eba5a49` (opt/issue-sync-run-cost) | `opus[1m]` | 5 | `pointer-routing/case-2-fix-released-transition` failed 1 of 5; `pointer-routing/case-4-advisory-url-captured` failed 1 of 5 |  |
| 2026-11-27 | `51a6a7cd` (feat/vetted-ops-unlisted-value-refusal) | `opus[1m]` | 1 | pass |  |
| 2026-11-27 | `7ba04297` (fix/vulnogram-pmc-followups) | `opus[1m]` | 1 | pass |  |
| 2026-11-27 | `ed5885cf` (fix/vulnogram-token-per-pmc-2) | `opus[1m]` | 1 | pass |  |
| 2026-11-27 | `ed5885cf` (feat/reporter-drafts-bcc-private-list-2) | `opus[1m]` | 1 | pass |  |
| 2026-11-26 | `1b258c9d` (review/2194) | `opus[1m]` | 1 | pass |  |
| 2026-11-22 | `93050ec5` (fix/1736-allocation-placeholder) | (unrecorded, `claude -p`) | 1 | pass | re-run after review fixes on #2194 |
| 2026-11-18 | `57480dcf` (fix/1736-allocation-placeholder) | `opus[1m]` | 1 | pass |  |
| 2026-11-18 | `add4ee52` (feat/security-skills-vetted-cve-ops) | `opus[1m]` | 2 | pass |  |
| 2026-11-18 | `9e979ff3` (feat/security-skills-vetted-cve-ops) | `opus[1m]` | 1 | pass |  |
| 2026-11-13 | `c22d5769` (feat/cve-tool-interface) | `claude-sonnet-5-5` | 10 | `step-2b-proposed-changes/case-2-milestone-missing-create` failed 1 of 2; `step-2b-proposed-changes/case-5-pre-announce-distributors` failed 2 of 2; `step-2b-proposed-changes/case-6-reporter-unresponsive` errored 1 of 2 | cross-model check for #1800; cross-model check for #1800 (re-run of infra failures) |
