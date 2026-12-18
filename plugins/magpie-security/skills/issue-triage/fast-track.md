<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-triage — fast-track mode (`--fast-track`)

Read from [`SKILL.md`](SKILL.md) when the invocation carries `--fast-track`:
at Step 3 for eligibility, at Step 5 for the grammar, at Step 6 for posting.

Without the flag the skill only proposes, and this file does not apply.
With it, a tracker whose disposition is already settled by the project's own
record can be offered as a **fast-track**: instead of a proposal that waits for
the team, the operator confirms the decision, a comment explaining it is
posted, and the sibling skill runs in the same pass.

This relaxes two rules for confirmed fast-tracks only, because the operator,
not the skill, takes the decision:
the [Step 2.6 hard rule](security-model-and-precedents.md) (*a rejection
precedent does not auto-classify INVALID*) and
[Golden rule 6](SKILL.md#golden-rules) (*never auto-escalate from a comment to
a mutation*). Everything else holds: every write and every outbound message
still has its own confirmation.

**Default: off.** Standalone triage is the team's discussion-starter, so the
operator opts in per run. [`security-issue-sync`](../issue-sync/SKILL.md)'s
bulk chain passes the flag to its first triage pass
([`bulk-mode.md`](../issue-sync/bulk-mode.md), step 5b), where the state-summary
email, when the run drafts one, lists every decision taken without the team;
an adopter turns that off with `triage_fast_track: off`. In either case the
decision comment `@`-mentions 1–3 team members, so the team is told even
without a summary.

## Eligibility (Step 3)

After classifying, mark a tracker as a fast-track candidate only when **every**
one of these holds. If any fails, or you are unsure whether it holds, it gets
an ordinary proposal.

1. **The class is `INVALID`, `INFO-ONLY`, `DEFENSE-IN-DEPTH` or
   `PROBABLE-DUP`.** Never `VALID`: allocating a CVE and rating severity stay
   team decisions. Never `FIX-ALREADY-PUBLIC`: it waits for the reporter, not
   the team. Never `UNCERTAIN`.
2. **There is a decided basis, not just a confident read** — at least one of:
   - a **STRONG precedent** from Step 2.6 (same code surface, same
     vulnerability class, same trust boundary) closed with the same
     disposition, whose *latest* disposition still stands (read its final
     comments: a decision later reversed is not a precedent), and no STRONG
     precedent pointing the other way. `<sm> precedent-signal` must report
     `lowers_to_invalid` for every fast-tracked class (never `raises_to_valid`,
     `neutral` or `trust_boundary_load_bearing`), and the basis may name only
     precedents that signal cited;
   - a **standing decision** recorded in
     [`canned-responses.md`](../../../../<project-config>/canned-responses.md)
     or the Security Model that names this exact shape — a code path, role or
     boundary the project has already ruled on and rejects every time it is
     reported — quoted verbatim from the current model or canned response
     (never from a tracker comment);
   - for `PROBABLE-DUP`, a **STRONG dedup match** (same root cause and same
     fix shape, or a GHSA ID collision) with an open or closed tracker.
3. **Confidence is high on the facts, not only the class.** The report adds
   no mechanism, entry point or affected version that the basis did not
   cover, and any safeguard the decision leans on was checked in the code, not
   taken from the report or the basis's text.
4. **Nobody is already discussing it.** No security-team member has commented
   on the tracker with a different view, and no reporter message newer than
   the import is waiting for an answer.
5. **No CVE is allocated** and no advisory is tied to the tracker.

Still compose the ordinary proposal (Step 4) for each candidate: it is what
posts if the operator declines the fast-track.

## Confirmation (Step 5)

List the candidates in their own group, **Fast-track candidates**, above the
class groups. Each line names the class, the basis (precedent link with its
one-line shape and closing date, the standing-decision quote, or the kept
tracker) and the sibling skill that would run.

- `NN:fast-track` — fast-track item NN. Only this per-item token decides:
  a plain `all` or `NN` posts a candidate as an **ordinary proposal**, so no
  decision is ever taken by a batch reply.
- `NN:propose` — post candidate NN as an ordinary proposal.
- `NN:edit …` with `NN:fast-track` re-drafts the decision comment and
  re-presents it; confirm it again.

Pass the candidates' item numbers as `fast_track_items` to `<sm> parse-reply`.
Its `fast_track_now` lists the decisions to post this turn; `post_now` never
contains them. A fast-track of a non-candidate, or one also skipped, proposed
or re-classified, is `ambiguous`: nothing posts.

## Posting (Step 6)

For each `fast_track_now` item, write its input and run
`<sm> render-fast-track`:

| Field | What it holds |
|---|---|
| `tracker`, `number`, `workspace`, `handles`, `roster`, `viewer`, `names` | As for `render-proposal` ([input fields](outcomes/proposal-input.md)): 1–3 `<sm> mentions` picks, so the team is told even when no state summary follows. |
| `class` | One of the four eligible classes; anything else is refused. |
| `reason` | One paragraph in the triager's own words; Security Model quotes in it are checked against `model_file` like a proposal's summary. |
| `basis` | `{kind: "precedent", precedents, precedent_signal}` — the rated precedents (`number`, `match_strength` STRONG, `closed_at`, `closed_as`, `one_line_shape`) and the `precedent-signal` output; or `{kind: "standing_decision", source: "security-model" \| "canned-responses", quote, canned_heading, anchor_url}` with `model_url` / `model_file` or `canned_file` / `canned_headings` at the top level; or `{kind: "dedup_match", kept_tracker, match}` for `PROBABLE-DUP` only. |
| `checks` | `facts_covered`, `safeguards_checked_in_code`, `no_open_discussion`, `no_cve`: each `true` only when eligibility items 3–5 hold; any other value is refused. |
| `canned_heading`, `canned_headings` | `INFO-ONLY`: the canned response the reporter reply uses. |

It renders one top-level comment headed `**Triage decision (fast-tracked)**`
with a `**Decided disposition: <CLASS>.**` line (a proposal reader never
matches these markers), the reason, the basis, why it was not held for
discussion, the `sibling` command, and how to object: *reply here if you
disagree — the tracker is reopened and re-triaged*. Post it through the same
`issue-comment` operation as a proposal, then invoke the sibling skill on that
tracker in the same pass: `security-issue-invalidate` (pass
`fast_tracked: true` to its `render-close`, so the closing comment cites this
decision rather than a team consensus) or `security-issue-deduplicate`.
Under Claude Code, invoke it through the `Skill` tool as
`magpie-security:issue-invalidate` or `magpie-security:issue-deduplicate`
(`magpie-security-issue-invalidate` or `magpie-security-issue-deduplicate` on a
pinned snapshot), and do not run its steps without that call: while the session
shows only `security-issue-triage` running, agent-guard refuses the sibling
skill's writes, which pass its own caller.
Each keeps its own confirmation gates — the reporter reply draft, the closing
comment, the label and board changes. A declined sibling leaves the tracker
open in `needs triage` with the decision comment; say so in the recap.

## After the fast-track

A fast-track is never the team's decision for any later step. A security-team
reply that disagrees, whenever it arrives, reopens the tracker if it was
closed and makes it a `--retriage` candidate; `security-issue-sync` looks for
those replies ([`bulk-mode.md`](../issue-sync/bulk-mode.md), step 5b).
