<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-triage — proposal composition

## Step 4 — Compose proposal comment

For each classified tracker, compose **exactly one** comment: write its prose to a file and run `<sm> render-proposal` ([input fields](outcomes/proposal-input.md)).
It lays out the `**Triage proposal**` header, the summary, the `**Proposed disposition: <CLASS>.**` line, the severity guess, the fix shape (for INVALID / INFO-ONLY the "why not" framing), the action items and the `@`-mention question.
Write the summary as one paragraph in the triager's own words, not a copy of the report: it cites the code location and the commit it was read at ([current-code check](gather.md)), quotes the Security Model section and links comparable trackers.
When `tracker.board_fields` turns on Area or Product, also pass the area label the code location falls under, and the product (scope) label where the mapping gives one, as `proposed_labels`, with the `label-list` read ([input fields](outcomes/proposal-input.md)): the tool refuses a label that is unmapped, missing from the tracker, or not in its kind's colour, so triage never invents one.

The tool adds what each class always carries, links bare references, replaces bare names, and refuses a CVSS score as severity, more than 3 handles, a handle off the roster or the triager.
`@`-mention routing (`<sm> mentions`) and the coherence self-check before presenting the draft: [`proposal-composition.md`](proposal-composition.md).

### `@`-mention routing

The skill picks **1-3 security-team handles** per comment from
the roster cached in Step 0. Priority order, applied
mechanically:

1. **PR-author of the analogous prior fix.** For each tracker,
   extract the code pointers (file paths, function names) from
   Step 2. Use only a pointer made of letters, digits and `. _ / -` that does not start with `-`;
   skip any other. For each one, run:

   ```bash
   gh search prs --repo <upstream> --json author,title,mergedAt,url \
     -- '<pointer>' security
   gh search prs --repo <upstream> --json author,title,mergedAt,url \
     -- '<pointer>' fix
   ```

   The most-recent matching PR's author is the **#1 pick** — they
   have the deepest current context. Cross-check against the
   security-team roster cached in Step 0; drop if not on the
   roster. If multiple PRs are recent, pick the one with the
   tightest title-match on the tracker's vulnerability class
   (e.g. "auth" / "deserialize" / "path traversal").

2. **Recent reviewer of the area.** For the same code pointer,
   find roster members who have reviewed recent PRs:

   ```bash
   gh pr list --repo <upstream> --search 'reviewed-by:<handle>' \
     --limit 100 --json files,reviews,mergedAt -- '<pointer>'
   ```

   Iterate the roster (cached in Step 0); the roster member with
   the most-recent review in the area is the **#2 pick**.

3. **Scope-default fallback.** Only if 1 and 2 yield nothing,
   fall back to the scope-based subset from
   [`<project-config>/release-trains.md`](../../../../<project-config>/release-trains.md).
   Pick **1 person**, not 3 — a single targeted ping outperforms
   a roster sweep. The project may declare per-scope expertise
   hints under a "Security team area-of-expertise hints"
   subsection of `release-trains.md`; honour those when present
   but do not require them.

**`<sm> mentions` applies the priorities and the cap.**
Write the candidates the searches found, most relevant first — `pr_authors` (rule 1), `reviewers` (rule 2), `topic_owners` (the override below), `scope_default` (rule 3) — with `roster`, `viewer` and the code `pointer`.
It picks at most one handle each from rules 1 and 2, adds topic owners up to the cap, falls back to one scope-default handle only when 1 and 2 found nobody (with the `fallback_note` to surface), and lists what it `dropped` and why.
Which PR or reviewer is the relevant one stays your read of the search results.

**Cache the routing decision per code area** within the run —
if 5 trackers all touch the same code area, the @-mention set is
identical for all 5 (computed once, re-used).

**Cap at 3 handles per comment**, prefer 2. The triager (cached
in Step 0 as `viewer_login`) is automatically excluded.

**Topic-specific override** (still applies on top of the above):
if a tracker is a variant of a recently-closed CVE, also tag
the `@`-handle of whoever owned that CVE's fix PR (the
topic-specific person has the richest context). Cap still
applies; if topic-specific puts you at the cap, drop the
scope-default fallback.

**Never tag the entire roster.** 12+ handles on every triage
comment trains the team to ignore the pings. If routing returns
more than 3 candidates, the cap forces a prioritised pick.

**Routing-failure fallback.** If the `gh search prs` queries
return nothing (new code area, no prior PRs), the skill stops
and surfaces *"no PR-history match for `<pointer>`; falling
back to scope-default — please confirm @-mentions before
posting"*. The user types the corrected handle(s) into the
proposal; the skill caches the decision for the rest of the
run so the same fallback doesn't recur on every tracker.

**Budget**: ≤ 2 `gh search prs` calls per unique code area
(across all trackers in a bulk run, post-caching). The cache
makes this trivially cheap even on large sweeps.

The roster source-of-truth is
[`<project-config>/release-trains.md`](../../../../<project-config>/release-trains.md);
the project-specific routing rules (which subset for which
scope) live in
[`<project-config>/project.md`](../../../../<project-config>/project.md).
If either file is missing or has no roster, the skill stops and
asks the user to populate it rather than guess.

### Coherence self-check before presenting the draft

Re-read the draft once with the report's text beside it. Verify:

- the draft accurately characterises **this** tracker (not the
  sibling vector you happened to be thinking about);
- the cited Security Model section actually contains the
  language quoted;
- the canned-response name (if `INFO-ONLY`) matches a real
  heading in
  [`<project-config>/canned-responses.md`](../../../../<project-config>/canned-responses.md);
- the linked sibling tracker (if `PROBABLE-DUP`) is open or
  closed appropriately for the proposed merge direction;
- the link-form self-check passes — every `#NNN` is a clickable
  link, every CVE ID is linked per
  [`AGENTS.md`](../../../../AGENTS.md#linking-cves).

A draft that fails the self-check is rewritten before being
shown to the user, not surfaced as a half-baked proposal.
