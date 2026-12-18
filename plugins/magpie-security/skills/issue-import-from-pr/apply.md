<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-from-pr — apply

## Step 7 — Apply

Sequenced. Each step depends on the previous one's output.

### 7a — Create the tracker through vetted-ops

Write the confirmed title, with the Write tool, to `<workspace>/import-pr-<N>-title.txt`
and the confirmed `render-body` text to
`<workspace>/import-pr-<N>-body.md`.

Serialize the exact Step 5c labels into a JSON array, `<labels-json>` below.
Do not invent or discard scope, PR-state, or security-marker labels.

For a GitHub tracker:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-import-from-pr issue-create-labeled <workspace>/import-pr-<N>-title.txt <workspace>/import-pr-<N>-body.md '<labels-json>'
```

The title derives from the attacker-controlled PR title, so it travels as a file: the dispatcher reads and validates it, and the shell never sees it.
The labels come from configuration, so they are written in the command.
Keep the command bare, with no `$(…)`, or it runs inside the sandbox and fails.
The report body travels through stdin.
All labels must be approved by the vetted-ops policy and are applied at creation.
On exit `5` (a label the policy does not list), follow [unlisted-value-ask.md](unlisted-value-ask.md).

Capture `number`, `node_id`, and `url` from the JSON response.

Stop on failure; never fall back to raw GitHub creation.

For non-GitHub trackers, use the existing `issue-create`
backend operation.

### 7b — Apply labels

Folded into 7a: the labels are set at creation, so there is no separate label call.

### 7c — Set milestone

`gh issue edit <new-issue-number> --repo <tracker> --milestone '<milestone>'`, unless the user chose to leave it unset.

### 7d — Pin to the `Assessed` board column

Run the orphan-issue path with the new issue's `node_id`, then set `Status` to `Assessed`, per [`backends/project-board.md`](backends/project-board.md#step-7d--pin-the-new-issue).

### 7e — Post the status-rollup comment

Write the Step 5e `text` to `<workspace>/import-pr-<N>-rollup.md` with the Write tool, then:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-import-from-pr rollup-append <new-issue-number> "Import from PR (<scope>, <upstream>#<N>)" <workspace>/import-pr-<N>-rollup.md
```

Without the secure setup, see [`backends/vetted-ops.md`](backends/vetted-ops.md).
It prints the rollup comment's URL (`…#issuecomment-<id>`); keep it for Step 8.

### 7f — Cleanup

Delete the title, body and rollup files under `<workspace>/import-pr-<N>-*`; they would otherwise accumulate.
