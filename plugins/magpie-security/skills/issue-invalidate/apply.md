<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-invalidate — apply

## Step 6 — Apply

In bulk mode with policy batching and two or more confirmed trackers, follow [`bulk.md`](bulk.md#step-6--bulk-apply) instead: the same sub-steps run as two batches, every rollup entry first and then the closing writes.

When the user chose to keep the tracker's CVE ID, `<sm> apply-plan` starts with a `6-cve` step: write its `files`, then run its `commands` in order, before 6a ([`kept-cve.md`](../cve-allocate/kept-cve.md#keeping-an-id)).

### 6a — Post the rollup entry first

`<scratch>` is the session scratch directory as an absolute path (fall back to `$TMPDIR`); `gh` may run outside the sandbox, where `$TMPDIR` differs, so pass it absolute paths.
`<workspace>` is the policy's vetted-ops workspace as the absolute path `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read policy` prints, never `<scratch>`: `rollup-append` and `rollup-amend-latest` read their body file only from there.

Post the rollup first, so the closing comment can link to its permalink.
Write the Step 5e entry body to `<workspace>/invalidate-<N>-rollup.md` with the Write tool and append it per the upsert recipe in
[`status-rollup.md`](../../../../tools/github/status-rollup.md):

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-invalidate rollup-append <N> "Closed as <reason>" <workspace>/invalidate-<N>-rollup.md
```

The action label is the Step 5e `label` (`Closed as invalid`, `Closed as defense-in-depth` or `Closed as info-only`;
`Defense-in-depth: hardening in progress (no CVE)` for a `defense-in-depth` `fix`, `Closed as defense-in-depth (hardening landed)` for a landed close); `<sm> apply-plan` prints the command with it filled in.

This runs through vetted-ops' `vetted-op-tracker` entry point, which the secure setup lets out of the sandbox (every write still asks).
Without the secure setup, the same operations are
`uv run --directory <framework>/tools/github-rollup github-rollup --repo <tracker> append|amend-latest|fold …`
and `uv run --directory <framework>/tools/github-body-field body-field --repo <tracker> get|set …`;
see [`tools/vetted-ops/README.md`](../../../../tools/vetted-ops/README.md#tracker-procedures-rollup-and-body-field-writes).

On a very old tracker with no rollup comment, the same call creates one with just the new entry.

The tool prints the rollup comment's URL (`…#issuecomment-<id>`) on stdout and nothing else.
Keep it: the closing comment's permalink uses that comment ID.

### 6b — Post the closing comment

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-invalidate issue-comment <N> <workspace>/invalidate-<N>-close.md
```

Body is the Step 5b shape with comment IDs substituted. The file must be one the vetted operation's workspace can read.

6b-6e run through `vetted-op`, not `vetted-op-tracker`: the tracker dispatcher runs only the rollup and body-field procedures (6a and the 6f amend), and refuses `issue-comment`, the label operations, `issue-close` and `board-archive-item` as *not a tracker procedure*.

### 6c — Apply labels

Run the `commands` `<sm> labels` prints, one per label:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-invalidate issue-add-label <N> '<reason-label>'
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-invalidate issue-remove-label <N> '<scope-label>'
```

One add per label of the close reason (`invalid`; `defense-in-depth` and `wontfix`; `info-only`; or the reason's `invalidate.reason_labels` entry).
A label, scope label or `reason_labels` value the policy does not list exits `5`: follow [`unlisted-value-ask.md`](unlisted-value-ask.md) for that write.
`gh issue edit --remove-label` ignores a label the issue does not carry, so the removals stay idempotent;
`<sm> labels` prints only the labels actually set, minus those `invalidate.keep_labels` in `<project-config>/project.md` keeps (Step 5a).

### 6d — Close the tracker

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-invalidate issue-close <N> 'not planned'
```

Use `not planned`, never `completed`, for every reason: the report was not resolved as a security fix.
The one exception is the landed `defense-in-depth` close, which closes with the `completed` reason: the hardening landed as a public fix.
A `defense-in-depth` `fix` skips 6d and 6e: the tracker stays open and on the board ([`defense-in-depth.md`](defense-in-depth.md)).

### 6e — Archive the project-board item

Run the `archive.command` that `<sm> board` prints for the item, which is the vetted `board-archive-item` operation:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-invalidate board-archive-item <item_id>
```

Check that the operation succeeded and returned the item id, and record it in the rollup if it differs.

Use `board-archive-item`, never `deleteProjectV2Item`: the archived item keeps its history,
and the team finds precedent for a future invalid close through the *Archived items* filter.

### 6f — Create the Gmail draft (security@-imported only)

Skip if PR-imported or the user chose `silent`.

Use the backend chosen in Step 5d:

- **`claude_ai_mcp`** (discouraged — rewrites URLs; only when the backend selection rule permits it): call `mcp__claude_ai_Gmail__get_thread`
  on `<tracker.threadId>` with `messageFormat: MINIMAL`, take
  the chronologically-last message's `id`, and call
  `mcp__claude_ai_Gmail__create_draft` with `to=<reporterEmail>`,
  `cc=security_cc`, `subject='Re: <root subject>'`,
  `body=<file>`, and `replyToMessageId=<that message id>`
  (a non-empty plan `bcc` is named in the proposal for the human to add). The
  draft lands attached to the inbound thread.
- **`oauth_curl`** (preferred): call the `oauth_curl drafts:create` script
  per [`draft-backends.md`](../../../../tools/gmail/draft-backends.md)
  with `threadId=<tracker.threadId>`, `to=<reporterEmail>`,
  `cc=security_cc`, `bcc=<the plan's bcc>`, `subject='Re: <root subject>'`,
  `body=<file>`. The draft lands attached to the inbound thread.
- **`maildir`** (when the drafting backend resolves to it): call
  `maildir-draft-create` per [*The Maildir backend*](../../../../tools/gmail/draft-backends.md#the-maildir-backend)
  with `--in-reply-to` the inbound report's `Message-ID`,
  `--to <reporterEmail>`, `--cc security_cc`,
  `--subject-file <file>` (holding `Re: <root subject>`, written with the Write tool) and `--body-file <file>`
  (it takes no Bcc: a non-empty plan `bcc` is named in the proposal for the human to add). The printed
  draft path stands in for the `draftId`.

Capture the returned `draftId`.
In bulk batch mode, create the drafts before batch 1 so the rollup entries carry their draft IDs, per [`bulk.md`](bulk.md#step-6--bulk-apply).
If 6a ran with a `<pending>` draft ID, GHSA comment URL or GHSA state in the *Reporter notification* line,
rewrite `<workspace>/invalidate-<N>-rollup.md` with the real values (re-run `<sm> render-rollup` with them) and run

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-invalidate rollup-amend-latest <N> "Closed as <reason>" <workspace>/invalidate-<N>-rollup.md
```

It keeps the entry's date and author, and refuses if someone else's entry has landed after it.

### 6g — Cleanup

Delete `<scratch>/invalidate-<N>-*.md` and `<workspace>/invalidate-<N>-*.md`.
