<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-invalidate — Step 5e rollup entry

Read from [`proposal.md` Step 5e](../proposal.md#5e--status-rollup-entry); `<sm> render-rollup` renders it.

Each `quotes` item is `{author, quote, comment}`, with `comment` the source comment's URL or id.
`notification` carries `case` and that case's values: `draft_id`, `thread_id` and `message_id` for `direct`;
`ghsa_id`, the posted `ghsa_comment_url` and the advisory's `ghsa_state` after the close for `ghsa_comment`; `ghsa_id` and `forwarder_contact` for `ghsa_forwarder`.
The tool refuses a quote missing one of its keys, and a GHSA case missing `ghsa_id` or `forwarder_contact`, rather than rendering a placeholder in the entry.
A `draft_id`, `ghsa_comment_url` or `ghsa_state` not known yet (the rollup is posted first, in 6a) renders as `<pending>` with `needs_amend: true`: amend the entry once the draft exists or the GHSA comment is posted (apply.md 6f).

Append a new entry to the existing rollup comment
(per
[`tools/github/status-rollup.md`](../../../../../tools/github/status-rollup.md)
upsert recipe) with the action label `Closed as <reason>` (`invalid`, `defense-in-depth` or `info-only`).
Draft only the entry body; Step 6a's tool writes the `<details>` envelope. Shape:

```markdown
**Closed as `<reason>` on <YYYY-MM-DD>** (decided in [comment](#issuecomment-<id>)).

**Reasoning** (verbatim from the team's discussion, capped at ~5 quotes):

- @<author>: > <quote 1> ([source](#issuecomment-<id>))
- @<author>: > <quote 2> ([source](#issuecomment-<id>))
- ...

**Canned response selected:** *<canned section name>* in [`canned-responses.md`](https://github.com/<tracker>/blob/<tracker-default-branch>/<project-config>/canned-responses.md#<anchor>).

**Reporter notification:** <one of — required line, never omit:>
- **`security@`-imported, direct-reporter mode:** Gmail draft `<draftId>` created on thread `<threadId>` anchored at message `<messageId>` — awaiting user review.
- **`security@`-imported, via-forwarder mode:** Forwarder-relay draft `<draftId>` to `<forwarder-contact>` on thread `<threadId>` per the matching adapter's `reporter_addressing_block` convention (clickable URL + paste-ready reporter-voice block) — awaiting user review.
- **`security@`-imported, `duplicate` disposition:** *(same as direct or via-forwarder above; the draft body MUST name the canonical CVE-ID per Step 5d).*
- **No notification owed — internal audit finding:** Tracker imported from project-internal markdown audit (`<source-markdown>`), no inbound `security@` thread, no reporter to notify.
- **No Gmail draft owed — GHSA-relay-only, operator has GHSA-write access:** GHSA-relay-only reporter channel (`GHSA-XXXX-XXXX-XXXX`); closure communicated as GHSA comment `<URL>` / advisory state set to `<withdrawn|informational>`. No Gmail reply needed.
- **Forwarder-relay draft owed — GHSA-relay-only, operator lacks GHSA-write access:** GHSA-relay-only channel (`GHSA-XXXX-XXXX-XXXX`); operator's account does not have GHSA-write on `<upstream>`. Forwarder-relay draft `<draftId>` queued to `<forwarder-contact>` requesting they post the closure comment on the GHSA on our behalf — awaiting user review.
- **PR-imported:** none (no reporter; per [Reporter credit policy](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-import-from-pr/SKILL.md#reporter-credit-policy-for-public-pr-imports)).
- **Indeterminate import path:** none (flag from Step 2 surfaced; user explicitly chose silent close).

**The Reporter-notification line is required on every invalidate
rollup entry.** Exactly one of the cases above must apply. If
none does (the channel is genuinely ambiguous), surface as a
blocker to the user before closing — do NOT post the rollup
entry without the line.

**Project board:** archived (item `<item-id>`).

**Next:** none — terminal disposition.
```

A `defense-in-depth` close ends on *"**Next:** file the public hardening PR (normal-process work, no CVE)."* instead.
A `defense-in-depth` `fix` opens with *"**Defense-in-depth: hardening in progress (no CVE) on <YYYY-MM-DD>**"*, its board line says the tracker stays on the board, and it ends on *"**Next:** `security-issue-fix <N>` writes the public hardening PR (no CVE, no advisory)."*;
a landed close opens with *"**Closed as `defense-in-depth` on <YYYY-MM-DD>: the hardening landed in <fix PR>**"* and ends on the terminal next step.

Start every body line at column 0 — leading spaces inside the `<details>` envelope render as a code block.
Trim the reasoning quotes to ~5 even when the discussion has more: the rollup is a navigation aid, not an archive.
