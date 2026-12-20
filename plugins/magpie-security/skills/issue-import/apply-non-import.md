<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import — non-import and rejection apply

Read from [Step 7](apply.md#step-7--apply-confirmed-imports) for every confirmed non-import action and every reject-without-tracker disposition.

## Non-import path

For each confirmed non-import (automated-scanner / consolidated /
media / cross-thread-followup / fix-already-public):

1. Draft the Gmail reply.
   - For `automated-scanner` / `consolidated-multi-issue` /
     `media-request` / `cross-thread-followup`: use the canned
     reply per the classification table in Step 3 (canned-response
     discipline applies).
   - For `fix-already-public`: use the *fix-already-public reply shape* from Step 5
     (`<sm> render-fix-public-reply`), with the PRs from the Step 2c match (or from the `NN:reject-with-public-fix <PR-URL>` override).
     **No tracker is created**; no finder credit is recorded.
     The Gmail thread carries the entire audit trail.
   - Every reply, canned or not, goes through the [pre-draft check](apply.md#step-7--apply-confirmed-imports) (`<sm> check-draft`) first:
     draft the `body` it returns, and only when it is `clean`.
   - Address it like the Step 7 receipt: `Re: <root subject>` on the inbound thread, `ccRecipients` with `security_cc`,
     and `bccRecipients` is `security_bcc` (the private list, when the project has no dedicated security list);
     never put the private list in To or Cc. A backend that takes no Bcc (`maildir`) gets the draft without it, and the proposal names it for the human to add.
2. If it is a cross-thread follow-up, optionally post a comment on the
   existing `<tracker>` issue cross-linking the new Gmail
   thread ID so the next sync picks it up.
   Write it to `<workspace>/crosslink-<N>-<threadId>.md` and post it with the run's other comments ([below](#posting-the-runs-comments)).
3. **Never comment on the public PR** for `fix-already-public` dispositions,
   per [`security-issue-import-from-pr`'s no-outreach rule](../issue-import-from-pr/SKILL.md#reporter-credit-policy-for-public-pr-imports):
   revealing that a security report came in about the PR leaks private-channel content into a public surface.
4. **Record the rejection on the rejections ledger** so the tracker-stats dashboard can count it;
   a reject-without-tracker disposition is otherwise invisible to every stat.
   After the Gmail draft is created, append a `<!-- rejection v1 -->` comment
   to the single open issue labelled `rejections-ledger` in `<tracker>`.
   This applies to **every reject-without-tracker disposition**:

   - `skip NN` with a canned reply,
     `NN:reject-with-canned <name>`, `NN:reject-with-public-fix
     <PR-URL>`;
   - a confirmed `automated-scanner` / `consolidated-multi-issue`
     / `media-request` canned reply.

   It does **not** apply to `spam` or `cve-tool-bookkeeping` (those
   are dropped silently — no disposition to record), and it
   **never** creates a security tracker.

   Resolve the ledger issue number **once per run** — the first rejection recorded looks it up and every later one reuses it as `<ledger-N>`:

   ```bash
   gh issue list --repo <tracker> --state open \
     --label rejections-ledger --limit 5 --json number --jq '.[0].number'
   ```

   Through vetted-ops, take the first `number` of
   `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import issue-list-label open rejections-ledger`
   (the label must be in the policy's `labels`; an exit `5` goes through [`unlisted-value-ask.md`](unlisted-value-ask.md)).

   **Skip a thread the ledger already records** — a re-run must not record the same rejection twice.
   One read checks every thread this run is about to record:

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import issue-comments-contain <ledger-N> "<threadId>,<threadId>"
   ```

   It prints one JSON line per ledger comment holding any of the ids, with the ids it `matched`;
   a thread that appears there already has its record: say so in the recap and do not post another.

   Render the record with `<sm> render-ledger --input <scratch>/rejection-<threadId>.json`
   (`date`, `reporter`, `title` — the thread subject, verbatim, the tool strips `Re:`/`Fwd:` —, `canned` slug, `thread` id, `archive`, `summary`):
   it keeps every value on one line, so attacker-derived text can neither add a key nor forge a second record,
   and writes `archive: unresolved (archive lag)` when no permalink is given.
   Write its `text` to `<workspace>/rejection-<threadId>.md` with the Write tool
   (`<workspace>` is the policy's vetted-ops `workspace`, which `vetted-op-read policy` prints, one file per record:
   the operation consumes each body file it posts).

   Record **`title:`** (the verbatim thread subject) and **`archive:`** (a stable mail-archive permalink) besides the mailbox `thread:` id:
   a bare threadId resolves only inside the one mailbox that holds it,
   while the permalink and title make each rejected report locatable and scannable for anyone auditing the ledger.
   Resolve the permalink from the project's configured mail archive
   (for ASF projects, PonyMail: search the list archive for the thread and take its `lists.apache.org/thread/<hash>` permalink);
   if the thread is not yet indexed, leave `archive` out
   and keep the mailbox `thread:` id so a later run can backfill it.

   Post it with the run's other comments ([below](#posting-the-runs-comments)); on its own it is

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-import issue-comment <ledger-N> <workspace>/rejection-<threadId>.md
   ```

   Never post the record with raw `gh api …/comments`: the agent guard blocks it (a record names the security list and the report's subject),
   and the vetted operation is the sanctioned route for private-tracker comments.
   A refusal naming the caller means the policy lacks the `issue-comment` grant for `security-issue-import`:
   keep the rendered record, tell the user which grant to add, and continue with the rest of the run.

   If the resolution returns no number (no ledger issue exists yet),
   surface a one-line note in the recap (*"no `rejections-ledger`
   issue found — rejection not recorded; create the ledger issue to
   enable the stat"*) and continue — never fall back to creating a tracker.
   **Note:** closes handled by [`security-issue-invalidate`](../issue-invalidate/SKILL.md) are **not** ledger entries —
   they are *tracked* closes the dashboard already counts, so adding them would double-count.

## Posting the run's comments

The ledger records and cross-link comments were confirmed with the rest of the import, so they post together, after the Gmail drafts are created:
write `{comments: [{number, file}], workspace, approval}` (every record and cross-link of the run, in proposal order;
`approval` is `approval.private_tracker_writes` from `vetted-op-read policy`) and run `<sm> comment-plan`.

- **`mode: batch`** (two or more comments, and the policy batches private-tracker writes): write its `manifest` to its `manifest_path` with the Write tool,
  run its `check`, show the user the summary it prints, and on their yes run its `run` with the `digest` `check` printed.
  On a `stopped` report, check whether the `unknown` entry landed before anything else, with the read this caller is granted:
  `issue-comments-contain <N> "<threadId>"` on its ledger issue or tracker (every record and cross-link names its thread id).
  Then resume as [vetted-ops: Batches of private-tracker writes](../../../../tools/vetted-ops/README.md#batches-of-private-tracker-writes) describes,
  with the renamed manifest and `--start-at`, never a rebuilt one: a record must not post twice.
- **`mode: single`** (one comment, or `approval` is `each`): run each of its `commands`, as a command line of its own.

The ledger lookup and the `issue-comments-contain` skip above still run first: a thread the ledger already records gets no entry here.
If the run stops after the drafts and before this batch, the comments are not posted yet and a re-run would not see them on the ledger:
post the pending comments (their body files are still in the workspace) before importing again.
