<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `draft` — convert to draft and deliver the violations

Use the [action recording protocol](../recovery.md#action-recording-protocol) around every operation below; the parent action finishes only after all operations or its stop/error path.

Sequence matters: convert first, then deliver the note.
Delivering before converting risks a "converted to draft" note on a still-open PR if the conversion fails.

1. **Ready label, when `details.strip_ready_label` is set** — remove it first, so the queue position is corrected even if a later step fails:

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label --caller pr-management-triage pr-remove-label <N> "ready for maintainer review"
   ```

   Handle [policy refusals](../interaction-loop.md#batch-execution-status) separately.
   Log a GitHub 422 "label does not exist" and continue.
   Surface any other confirmed GitHub failure and proceed with the conversion and note.
2. **Convert** — skip when the PR is already a draft, or the author is a collaborator (never draft a collaborator's PR; the classifier already turns that into `comment`):

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-draft <N>
   ```

   If the operation is refused or fails, surface the error and **do not** deliver the note.
3. **Deliver the note** — [`deliver-note.md`](deliver-note.md), action `draft`.
   On failure after a successful conversion: surface it and leave the PR a draft; the next sweep re-delivers. Do not roll back the draft.

The merit-discussion exception never reaches this file: a ready PR with a maintainer review thread in flight arrives as [`comment`](comment.md) with `details.degraded_from: draft`.
