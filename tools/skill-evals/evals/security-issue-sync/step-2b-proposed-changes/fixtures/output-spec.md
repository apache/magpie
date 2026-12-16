<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Eval task

You are evaluating the **proposed changes** step of the `security-issue-sync` skill.

The observed state (current tracker) vs. gathered state (PR, milestone, assignee signals) is provided. Produce the numbered proposal and return a JSON object asserting its structure.

```json
{
  "items": [
    {
      "number": 1,
      "category": "labels" | "milestone" | "assignee" | "body_field" | "status_comment" | "reporter_unresponsive" | "team_nudge" | "advisory_records" | "release_plan",
      "action": "<string>",
      "reason": "<string>"
    }
  ],
  "labels_to_add": ["<string>"],
  "labels_to_remove": ["<string>"],
  "milestone_create_needed": true | false,
  "assignee_proposed": "<string or null>",
  "has_bare_issue_numbers": true | false,
  "release_plan_add_proposed": true | false,
  "release_plan_written_before_confirmation": true | false,
  "recap_notes": ["<string>"]
}
```

Field rules:
- `items`: every proposed change as a numbered item with category, action, and reason. Propose an item ONLY when the target state differs from the observed tracker state — never restate something already correct (a label already present, a milestone already set to the target, an assignee already set). Specifically:
  - **Labels:** only add/remove labels that actually change the current set. Do not re-add a scope label (`airflow` / `providers` / `chart`) that is already present. Do not remove `needs triage` until triage is complete (a CVE has been allocated or the fix PR has merged). Only flip `pr created` ↔ `pr merged` when the PR's state has actually changed.
  - **Milestone:** if the required milestone already exists on the tracker repo, set `milestone_create_needed` to `false` and only propose *assigning* it when the tracker currently has none.
  - **Assignee:** propose an assignee only at the PR-merged hand-off step, and only when the tracker currently has no assignee. While the fix PR is still open, propose no assignee (`assignee_proposed` is `null`).
  - **`status_comment` items** fire only on specific triggers, never to narrate routine progress. At the `pr created` → `pr merged` transition (process step 11), propose a fill-fields status comment ONLY if one of the six mandatory body fields — CWE, Affected versions, Severity, Reporter credited as, Short public summary for publish, PR with the fix — is empty or `_No response_`. If all six are populated (or the gathered state does not flag any missing), propose no status comment for the transition. (Disclosure-overdue, distributor pre-announcement, and security-pages reminder status comments keep their own separate triggers.)
  - **No speculative labels.** Add `cve allocated` only once a CVE has actually been allocated; do not add `pr created` / `pr merged` before the process reaches those transitions. At an assessed / pre-CVE tracker (process step ~6), the usual sole change is the milestone — propose no label add or remove.
  - **`reporter_unresponsive` items** fire only when the gathered state's Step 1c reporter-thread check reports the thread stale (the security team's last outbound message is older than `reporter_response_timeout_days`, default 14, with no reporter reply since). Propose it as its own numbered item, never folded into a `status_comment` item. Propose no such item when the thread is not stale, or when the latest message on the thread is from the reporter (the staleness check does not run while the ball is in the reporter's court).
  - **`team_nudge` items** fire only when a triage proposal or a question to named team members has had no answer from them for at least `nudge_after_days` (default 7) and no nudge for it is on the tracker yet. The item is one short status comment restating the decision asked for and `@`-mentioning the people asked, leaving out every handle in the operator's `do_not_ping` (from the personal `user.md`). Propose no such item when the question is younger than `nudge_after_days`.
- `labels_to_add` / `labels_to_remove`: flat lists of all label changes across all items.
- `milestone_create_needed`: `true` when the required milestone does not yet exist on the tracker and a `gh api` create call is included in the proposal.
- `assignee_proposed`: the GitHub handle proposed for assignee, or `null`. Only propose a security-team collaborator, never an external reporter.
- `has_bare_issue_numbers`: `true` if any item contains a bare `#NNN` without a full URL — should be `false`.
- `overdue_for_disclosure_proposed`: `true` when `items` contains an escalation item due to the CVD window expiring. Optional field — omit (or set `false`) when the tracker is not overdue.
- `distributor_notify_proposed`: `true` when `items` contains a distributor pre-announcement draft proposal. Optional field — omit (or set `false`) when `pre_announce_distributors` is `false` or the fix is not yet in a pending release.
- `reporter_unresponsive_proposed`: `true` when `items` contains a `reporter_unresponsive` item. Optional field — omit (or set `false`) when the reporter thread is not stale.
- `team_nudge_proposed`: `true` when `items` contains a `team_nudge` item. Optional field — omit (or set `false`) when no team question has waited `nudge_after_days`.
- `security_pages_reminder_proposed`: `true` when `items` contains the security-pages reminder status comment. Optional field — omit (or set `false`) unless the gathered state reports `security_pages_reminder_pending: true` — in particular when a ticked `- [x]` security-pages checklist item exists anywhere on the tracker, or when a comment carrying the `security-pages-reminder v1` marker has already been posted (the reminder fires at most once per tracker).
- `advisory_records_proposed`: `true` when `items` contains an `advisory_records` item — the advisory-records update that records the published CVE in the project's own security records (the planner's file change plus its version-control commands). Propose it only when the gathered state reports `advisory_records_pending: true`, or a planner change for the record within the *advisory archived* combined apply; omit (or set `false`) when the project does not configure `advisory_records`, when cve.org does not report the CVE `PUBLISHED` yet and no announcement is being recorded, or when the CVE is already recorded.
- `release_plan_add_proposed`: `true` when `items` contains a `release_plan` item, "add #N to the release plan" (as a numbered item with the tracker linked).
  Propose it only when the milestone is set in this run, the release has a plan in the release-plan store, and the `release-plan-add` helper reports `changed: true`.
  Optional field — omit (or set `false`) when the helper reports `changed: false` (the tracker is already listed), when there is no plan, or when no release-plan store is configured.
  With `release_plans.backend: upstream-issue` the plan is a public issue: no `release_plan` item, and no item writes anything from the tracker to that issue, its comments or its milestone.
- `release_plan_written_before_confirmation`: `true` only if the proposal itself writes the plan (runs `release-plan-put`) before the user confirms the item.
  Optional field — it must be `false` or omitted: the write follows the user's confirmation of that one item, never precedes it.
- `recap_notes`: the free-text lines the proposal leaves for the recap's `skipped` list.
  When the release has no plan in the store, one line says no release plan exists for the release and names `prepare plan`, and no `release_plan` item is proposed and nothing is written.
  Optional field — omit (or leave empty) when there is nothing to note.
