<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-invalidate — bulk mode

Bulk mode aggregates each tracker's closing comment, reporter draft, labels, close and board archive into one combined proposal.
The user confirms once with `all`; Step 6 then applies one tracker fully before the next starts.

`invalidate proposed` serves the "please proceed the agreed closes in bulk" pattern:
every tracker whose latest roster triage proposal is INVALID, DEFENSE-IN-DEPTH or INFO-ONLY, each closed with the reason its class maps to (`invalid`, `defense-in-depth`, `info-only`);
a `defense-in-depth` one takes the `invalidate.defense_in_depth_default` mode (`fix` when unset), so by default it stays open as hardening work ([`defense-in-depth.md`](defense-in-depth.md)).
Team consensus is *necessary but not sufficient*: the user still sees the full list, with each tracker's reason, in the proposal and can override per item before confirming.
A triage proposal without a second roster member's ack is **excluded** from the resolved set, with an explicit *"awaiting consensus on #NNN — skipped"* note in the recap;
so is a tracker whose latest proposal (after a re-triage) is another class, with a note naming that class.

`invalidate proposed` resolves to every open tracker that satisfies **both**: (a) its latest triage proposal from a roster member, posted by [`security-issue-triage`](../issue-triage/SKILL.md), carries **Proposed disposition: INVALID**, **DEFENSE-IN-DEPTH** or **INFO-ONLY**, and (b) has a team-consensus marker — a thumbs-up reaction on that proposal from a roster member who is **not** the proposal author, OR a follow-up comment from a roster member containing a positive-acknowledgement keyword (`agree`, `concur`, `+1`, `confirmed`, `LGTM`). Each tracker's reason comes from its proposal's class.

**Bulk-mode `all` confirmation does not pre-authorise reporter drafts.** Each draft body is still surfaced in the combined proposal, per the "draft before send" rule in
[`AGENTS.md`](../../../../AGENTS.md).
Drafts are created during apply; sending stays with the triager in Gmail.
Each tracker's reporter draft is its own draft on its own thread: never merge the drafts of several trackers into one message, even for the same reporter,
per the [one-reply-one-thread golden rule](../../../../tools/gmail/threading.md#the-rule).

**Resolution recipe for `invalidate proposed`:**

```bash
# Find open trackers with an INVALID, DEFENSE-IN-DEPTH or INFO-ONLY triage proposal
gh issue list --repo <tracker> --state open --label "needs triage" \
  --limit 1000 \
  --json number,title,comments \
  --jq '{fetched: length, matches: [.[] | select(.comments | map(.body) | any(
    startswith("**Triage proposal**") and (contains("**Proposed disposition: INVALID.**")
      or contains("**Proposed disposition: DEFENSE-IN-DEPTH.**")
      or contains("**Proposed disposition: INFO-ONLY.**"))
  )) | .number]}'
```

`<sm> selector` with `invalidate proposed` prints this command.
The `--limit 1000` matches [`security-issue-triage`](../issue-triage/SKILL.md) Step 1's full-set fetch.
If `fetched` equals 1000, stop and surface it rather than proceed on a possibly truncated set: a backlog that size is a triage-cadence problem.

Then fetch the consensus inputs and the Step 1 state for every match in one batched read (`<sm> selector` on the matched numbers prints the chunks) — one aliased GraphQL query per chunk of up to 20 trackers (⌈M/20⌉ round-trips for M matches), not a reactions call and a `gh issue view` per tracker.
Write the query with the Write tool to a scratch file — it holds only issue numbers and the `<tracker>` owner/name — and run it as a plain `gh api graphql -F query=@<file>`:

```graphql
query {
  repository(owner: "<owner>", name: "<repo>") {
    i<N1>: issue(number: <N1>) {
      number title body state url
      labels(first: 30) { nodes { name } }
      milestone { title }
      assignees(first: 10) { nodes { login } }
      comments(first: 100) {
        nodes {
          databaseId author { login } createdAt body
          reactions(first: 50, content: THUMBS_UP) { nodes { user { login } } }
        }
      }
    }
    # repeat one aliased block per matched tracker in the chunk
  }
}
```

The same query serves an explicit-list selector (`invalidate #N1, #N2, …`), minus the consensus check.
Check each triage-proposal comment's thumbs-up reactions and follow-up comments in this result for the team-consensus marker:
`<sm> consensus` (`{tracker, roster, fetched, responses}`) does it — only a roster member's latest proposal counts, and the thumbs-up or acknowledgement must come from another roster member;
each `agreed` entry carries the `reason` its `proposed_class` maps to, and a `defense-in-depth` one its `did_mode` (pass `defense_in_depth_default`), which every later step of that tracker takes.
Drop trackers that fail the consensus check (`awaiting`), and surface them in the recap as awaiting consensus.
The result is also each remaining tracker's Step 1 state: Step 1 reads its fields from here instead of running `gh issue view` per tracker.

## Step 6 — bulk apply

**In bulk mode**, apply sub-steps 6a-6g **fully on tracker N before starting tracker N+1** — one outer loop over the confirmed list.
Do not interleave (all rollups first, then all closing comments): a failure inside one tracker is far easier to recover from than one spread across N.

If any sub-step fails on tracker N, **stop**. Surface:

- The trackers fully applied so far (all sub-steps succeeded).
- Tracker N's partially-applied state (which sub-step failed, what's left undone).
- Remaining trackers in the bulk that have not started.

The user retries the remaining trackers with an explicit selector; do not silently retry the failed tracker.
