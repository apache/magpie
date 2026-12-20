<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `close-stale` — close a stale draft with its notice

Use the [action recording protocol](../recovery.md#action-recording-protocol) around every operation below; the parent action finishes only after all operations or its stop/error path.

Batchable, but each PR still shows its preview and waits for `Y` / `n`: these closes are rarely wrong, and very wrong when they are.

1. **Ready-label recheck** — the PR must not carry the ready label (Sweep 4 owns those). The [optimistic lock](deliver-note.md#0-optimistic-lock) read shows the labels; drop the PR from the sweep if it gained the label.
2. **Deliver the notice** — follow [`deliver-note.md`](deliver-note.md) with action `close-stale` and pass the PR entry's `details` object via `--details-json`.
   The renderer selects the notice from `details.variant` (`triaged` or `untriaged`).
3. **Close:**

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-close <N>
   ```

   If the close is refused or fails, report it for that PR; never retry it with plain `gh`.

No label: these are not quality-violation closes.
A mistaken close is reopened by the maintainer by hand; the skill never reverses its own mutation without a fresh confirmation.
