<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import — batched tracker writes

Read from [Step 7](apply.md#step-7--apply-confirmed-imports) when two or more imports are confirmed and the approved vetted-ops policy sets `approval.private_tracker_writes` to `batch` or `none`.

## Batched phases

With two or more confirmed imports, read `approval.private_tracker_writes` from
`~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read policy`.
When it is `batch` or `none`, run the tracker writes below as batches
([vetted-ops → Batches of private-tracker writes](../../../../tools/vetted-ops/README.md#batches-of-private-tracker-writes)) instead of one call each.
A batch cannot use a number an earlier entry of the same batch creates, so each phase is its own batch:

1. **The creates.** Render every body and title (item 1), then write `<workspace>/batch-import-create.json` with one `issue-create-labeled` entry per candidate, in proposal order.
   Run `batch-check` on it, show the user its summary, and on their yes run the batch with the digest it printed:
   `vetted-op-tracker-batch` under `batch`, `vetted-op-tracker-batch-unprompted` under `none`.
   Take each tracker's `number`, `node_id` and `url` from the output line after its `[i/n]` header.
2. Read `board-item <N>` for each new tracker (reads never prompt).
   Only when some have no board item: a batch of `board-add-item <node_id>` entries, whose output lines give the new item ids.
3. Draft the receipts (item 4): Gmail drafts, never part of a batch.
4. **The rest.** One manifest with, per tracker, `board-set-status <item_id> "Needs triage"`, an `issue-comment` per [reporter-material comment](attachments.md#reporter-material-comments) and the item 5 `rollup-append`.

Every manifest is checked, shown and confirmed before it runs: two or three prompts for the whole import.
A `batch-check` or create that exits `5` names labels the policy does not list: follow [unlisted-value-ask.md](unlisted-value-ask.md).

On a `stopped` report, the `unknown` entry may or may not have taken effect.
Before anything else, read the tracker for it (`issue-list-with-bodies` or `issue-view` for a create, `board-item` for a board move, `issue-comments` for a rollup entry) and tell the user which entries succeeded, what the unknown one turned out to be, and which did not run.
Then fix the cause and propose a new manifest with the `not_run` entries, plus the unknown one only if it did not take effect: their body files are still in the workspace.
The old manifest is gone after the run; never rebuild it whole, or the entries that succeeded run twice.
With `each`, a refusal saying batching is off, or a single import, run each write as its own call as below.
Rejections-ledger records and cross-thread comments post as their own batch, per [apply-non-import.md](apply-non-import.md#posting-the-runs-comments).
Fold-ins (another finder's credit added to an existing tracker) are not part of any batch yet.
`advisory-comment` receipts may join the phase 4 manifest (*The rest*) when the caller is granted `advisory-comment`
([vetted-ops: Batches of private-tracker writes](../../../../tools/vetted-ops/README.md#batches-of-private-tracker-writes)):
each summary line shows the advisory and the receipt's first line, and such a manifest runs only on `vetted-op-tracker-batch`, never `-unprompted`.
