<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `close` — close with the reasoning and the quality-violations label

Use the [action recording protocol](../recovery.md#action-recording-protocol) around every operation below; the parent action finishes only after all operations or its stop/error path.

Always per PR, never batched — even inside a `close` group the maintainer confirms each one.
Deliver the reasoning **first**, so the description already explains the close when the close notification fires.

1. **Deliver the note** — [`deliver-note.md`](deliver-note.md), action `close`.
2. **Close** — skip when `details.skip_close` is set (a maintainer review discussion is in flight on a ready PR; the PR stays open with both labels for a human to decide, and the preview must say so):

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-close <N>
   ```

   If the close is refused or fails, report it and do not add the label; never retry it with plain `gh`.

3. **Label** — when `quality_violations_close` is configured and the label exists on the repo:

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label --caller pr-management-triage pr-add-label <N> "closed because of multiple quality violations"
   ```

   A missing label is a one-line warning, not a failure; a label the policy's `[values] upstream_labels` does not list exits `5` — group it into the run's [unlisted-value ask](../unlisted-value-ask.md) and carry on with the close.

When `details.strip_ready_label` is set and the PR is being closed, remove the ready label after the note as in [`draft.md`](draft.md) step 1.
