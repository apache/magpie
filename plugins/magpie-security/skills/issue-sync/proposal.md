<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-sync — build the proposal

## Step 2 — Build a proposal (do not apply anything yet)

Produce a single, compact summary for the user with three sections:

### 2a. Observed state

A bullet list of the facts gathered in Step 1 — current labels, milestone,
assignees, linked PRs, mailing-thread status, and the process step the issue is
currently at. Include `security_cc`, `cc_fallback` and `security_bcc` from pre-flight
when a draft is proposed, and surface any missing-configuration warning.
Keep it tight.

### 2b. Proposed changes

For each signal surfaced in Step 1d (mined comments / mail), emit a numbered proposal item,
translated through the *"when X is observed, propose Y"* table in [`signals-to-actions.md`](signals-to-actions.md)
(label flips, milestone moves, body-field updates, status comments, draft emails, board moves, CVE-record regen + push, RM hand-off,
and the reporter's not-yet-posted PoC, suggested fix, patches and attachments as [reporter-material comments](../issue-import/attachments.md#reporter-material-comments)).

One row carries policy rather than convention, so it is restated here.
When Step 1c marks the reporter thread **stale** — the team's latest
outbound message is older than
`security_inbox.reporter_response_timeout_days` with no reporter reply
since — the proposal is to **proceed**, not to chase:

> *N.* Reporter has not replied in **`<days>` days** — propose
> proceeding with fix and announcement without further reporter
> sign-off, per [ASF security policy](https://www.apache.org/security/committers.html).

Do not instead propose a follow-up reply asking the reporter to confirm
they are still engaged.
An unresponsive reporter must not block the team from moving through
discussion, fix, release and advisory, and a nudge dressed as an action
item reads as though it does.
The item is a proposal only: it flips no label, closes nothing, and
sends nothing until the user confirms.

### 2c. Next-step recommendation

Next-step examples, the release-manager lookup, and the CVE handoff and linking rules: [`next-step.md`](next-step.md).
