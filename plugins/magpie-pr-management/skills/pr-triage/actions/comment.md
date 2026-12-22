<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `comment` — deliver the violations without a state change

Use the [action recording protocol](../recovery.md#action-recording-protocol) around every operation below; the parent action finishes only after all operations or its stop/error path.

1. **Ready label, when `details.strip_ready_label` is set** — remove it before the note unless `details.merit_discussion` is set:

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label --caller pr-management-triage pr-remove-label <N> "ready for maintainer review"
   ```

   Handle [policy refusals](../interaction-loop.md#batch-execution-status) separately.
   A GitHub 422 "label does not exist" is benign.

2. **Deliver the note** — [`deliver-note.md`](deliver-note.md), action `comment`.

When `details.merit_discussion` is set the label stays, and the preview must say so, quoting the maintainer-opened unresolved thread(s) that kept it — when the action was degraded from `draft` (`details.degraded_from`), say that too.
The security-language note ([row 7b](../classifications/security-language-signal.md)) uses this file as well, with its own body.
