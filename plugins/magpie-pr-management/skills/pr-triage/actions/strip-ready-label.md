<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `strip-ready-label` — hand an author-court PR back

Use the [action recording protocol](../recovery.md#action-recording-protocol) around every operation below; the parent action finishes only after all operations or its stop/error path.

Used by [Sweep 4](../classifications/sweep-4-stale-ready-label.md) only, when the next move to make the PR mergeable is the author's.
A maintainer-court PR is never passed here.

The strip and its author-facing action are one unit of work, in this pass, and the strip is never silent:

1. **Deliver the note and audit marker** — [`deliver-note.md`](deliver-note.md), action `strip-ready-label`, with the group entry's `details` (`author_action`, `audit_marker`, `fold_into_audit`).
   When the author-facing action is itself a note (`ping`, `request-author-confirmation`), it is folded into the same body; a quality-flag `comment` or `draft` keeps its own body, and the audit marker accompanies it.
2. **Remove the label** — after the note, never before:

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label --caller pr-management-triage pr-remove-label <N> "ready for maintainer review"
   ```

Handle [policy refusals](../interaction-loop.md#batch-execution-status) separately.
A GitHub 422 "label does not exist" is benign.
Surface a 404 or network error with the PR number without retrying.
Any other GitHub failure stops the batch.
