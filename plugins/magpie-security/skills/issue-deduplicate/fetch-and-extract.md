<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-deduplicate — fetch, classify and extract

## Step 1 — Fetch and classify both trackers

```bash
gh issue view <keep>  --repo <tracker> --json number,title,state,body,labels,milestone,assignees,author,comments,createdAt
gh issue view <drop>  --repo <tracker> --json number,title,state,body,labels,milestone,assignees,author,comments,createdAt
```

Keep `comments` (Step 2's CVE-JSON-attachment check, Step 5's fold-legacy sub-step) and `createdAt` (orders the mailing threads in Step 3, earliest report first).

Write `{tracker, scope_labels, keep, drop}` — each side `{number, state, labels, cve_link, cve_state}`, the *CVE tool link* read from its body — and run `<sm> classify`.
When both sides carry a CVE, also pass `unused_ids`, `ledger` and the dropped side's `cve_shared`, per [when an ID may be kept](../cve-allocate/kept-cve.md#when-an-id-may-be-kept).
Its `verdict` is `proceed`, `blocked` (show every `blockers` entry) or `probe` (run `cve-tool fetch --cve-id <CVE-ID> --state-only --pmc <pmc>` for each `probe` CVE, with `<pmc>` the project's `cna_private_owner` from `<project-config>/project.md`, pass the state it prints as `cve_state`, and classify again).
It checks:

- Both trackers are in state `open`.
  Merging into or out of a closed tracker is almost always a mistake:
  surface it as a blocker if either side is already closed and ask the user to confirm.
- Both have the **same scope label** (see the golden rule), and exactly one each.
  If the scope labels differ, the merge is refused: this is a
  multi-scope report to be handled by `security-issue-sync`'s scope-split flow instead.
- Neither tracker is already labelled `duplicate`.
  That would mean a partial merge was left half-done: surface it as a blocker and let the user decide how to recover.
- The CVE rules of *Inputs*: a CVE only on the dropped side means keep that side instead, a `public` record refuses the merge,
  and with two CVEs the kept one must be at least as far along; its `retract` names the dropped side's CVE, which item 7 keeps for the next issue or retracts as `unused.action` says (`ask`: put its `reason` to the user first).

## Step 2 — Extract the per-field values from both

Write `{keep, drop, body_fields}` — each side `{number, body, labels, milestone, comments}` from Step 1 — and run `<sm> fields`.
It reads every template field of both bodies through github-body-field (a field it will not decide on stops the merge),
with each side's labels, milestone and whether it carries a CVE JSON attachment (only the kept side's is regenerated in Step 5),
and flags `cwe_conflict` (two different CWEs: a blocker for the triager, never silently picked)
and `severity_propagation_risk` (the dropped side's severity differs: it is never carried over).
Per-scope milestone conventions live in [`<project-config>/milestones.md`](../../../../<project-config>/milestones.md).
