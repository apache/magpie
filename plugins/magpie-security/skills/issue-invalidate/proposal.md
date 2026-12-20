<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-invalidate — build the proposal

## Step 5 — Build the proposal

Surface every change to the user before any write.

### 5a — Labels

- **Add:** the reason's labels — `invalid`; `defense-in-depth` and `wontfix`; or `info-only` — unless `invalidate.reason_labels` in `<project-config>/project.md` names others for that reason.
- **Remove:** `needs triage`, the scope label and `pr created` / `pr merged`, when set (the public PR stays open as normal-process work, but is no longer the security fix).

The `security issue` label **stays**: it pins the tracker to the board's filter and keeps it findable for closed-class history.
`invalidate.keep_labels` in `<project-config>/project.md` keeps removable labels (`scope`, `pr`, or a literal name);
`needs triage` is always removed and the reason's labels always added.
`<sm> labels` (`{labels, scope_labels, keep_labels, reason, reason_labels, did_mode, fix_pr, tracker, number}`) prints the `outcome`, the lists, any `labels_kept` and `warnings`, and the vetted `issue-add-label` / `issue-remove-label` `commands`; run each as printed, never edit its flags.

### 5b — Closing comment on the tracker

Brief, process-shaped: `<sm> render-close` (`{decision_comment, rollup_comment, notification_case, backend, reason, outcome, fix_pr}`) renders it, with the reason, the deciding comment, the rollup and where the reply is (or why there is none).
When the deciding comment is a triage [fast-track decision](../issue-triage/fast-track.md), pass `fast_tracked: true`: the comment then cites that decision, not a team consensus.
Post the rollup first (6a) so its comment ID exists. Shape: [`outcomes/closing-comment.md`](outcomes/closing-comment.md).

### 5c — Project-board archive

`<sm> board` (`{tracker, number, scratch, project_number, project_node_id}`) prints the [introspection](../../../../tools/github/project-board.md#introspection--find-the-itemid-and-current-column) query file and command;
run it again with the returned `items` for the vetted `board-archive-item` command, or its `not on the board` note.

If the introspection query returns no item, skip the archive and note in the rollup that the tracker was already off the board — informational, not a blocker.

### 5d — Email draft (security@-imported only)

Skip cases, recipients, subject, body, backend selection, and the existing-draft check: [`reporter-draft.md`](reporter-draft.md).

### 5e — Status-rollup entry

Write `{tracker, number, date, decision_comment, quotes, canned_section, notification, board, reason, outcome, fix_pr}` and run `<sm> render-rollup`; append its `text` with its `label` (`Closed as <reason>`) as the action label in 6a.
**The Reporter-notification line is required:** `notification.case` is the one the Step 5d `draft-plan` names;
with none, the tool refuses and the close stops until the user resolves the channel. Entry shape and every case's line: [`outcomes/rollup-entry.md`](outcomes/rollup-entry.md).

### 5f — Confirmation forms

Surface the full proposal — labels, closing comment, archive
target, email draft (when applicable, fully rendered), rollup
entry — and ask:

`go` / `proceed` / `yes` (apply as proposed), `email: <freeform>` (replace only the draft body), `canned: <section name>` (re-pick and re-augment),
`as: <reason>` (re-render with another close reason, or `as: defense-in-depth fix` / `close` for the other mode), `silent` (skip the draft deliberately, saying why in the rollup) or `cancel` / `none` (nothing applied).

The user must confirm explicitly; `<sm> parse-reply` (`{reply, draft_proposed, reason, did_mode}`) maps the reply, and anything else is `ambiguous`: ask again.
Unlike `security-issue-import`, this skill does **not** default to apply:
the close is a terminal disposition and the email draft is a message attributed to the security team.
