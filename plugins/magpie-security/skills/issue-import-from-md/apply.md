<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-from-md — apply

## Step 5 — Apply (per kept finding, in order)

For each finding the user did not `skip`, run Steps 5a-5f.
The batch is a serial loop, **not** parallel, so the `gh` calls and board mutations stay within GitHub rate limits.

### 5a — Create the tracker through vetted-ops

For each confirmed finding, use `issue-create-labeled`
instead of raw `gh api` or `gh issue create`.

Write the confirmed title, with the Write tool, to
`<workspace>/import-md-<basename>-<index>-title.txt`
and confirmed rendered body to
`<workspace>/import-md-<basename>-<index>-body.md`.

For a GitHub tracker:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-import-from-md issue-create-labeled <workspace>/import-md-<basename>-<index>-title.txt <workspace>/import-md-<basename>-<index>-body.md '["needs triage","security issue"]'
```

The finding title is attacker-controlled, so it travels as a file: the dispatcher reads and validates it, and the shell never sees it.
Keep the command bare, with no `$(…)`, or it runs inside the sandbox and fails.
The body travels through stdin.
The configured security labels are validated and applied atomically at creation.
On exit `5` (a label the policy does not list), follow [unlisted-value-ask.md](unlisted-value-ask.md).

Capture `number`, `node_id`, and `url` from the JSON response.

If creation fails, record it for this finding (5f). Never retry using
raw GitHub commands.

For non-GitHub trackers, preserve the existing `issue-create`
backend operation.

### 5b — Apply labels

Folded into 5a: the labels are set at creation, so there is no separate label call.

### 5c — Pin to the `Needs triage` board column

Run the orphan-issue path with the new issue's `node_id`, then set `Status` to `Needs triage`, per [`backends/project-board.md`](backends/project-board.md).

### 5d — Post the status-rollup comment

First, when the findings file ships companion files for this finding (a patch, a reproducer, a log, a PoC the finding names next to the markdown file), post them, unasked and listed in the Step 4 proposal,
as [reporter-material comments](../issue-import/attachments.md#reporter-material-comments) (`kind: scan` for tool output, `reporter` for a person's findings):
`render-material`, then `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-import-from-md issue-comment <new-issue-number> <workspace>/<file>` per comment, and say so in the rollup entry.
The finding's own sections are already in the body.

Write the Step 3e `text` to `<workspace>/import-md-<basename>-<index>-rollup.md` with the Write tool, then append it, with the Step 3e `label_shell` as the action label:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-import-from-md rollup-append <new-issue-number> <label_shell> <workspace>/import-md-<basename>-<index>-rollup.md
```

Without the secure setup, see [`backends/vetted-ops.md`](backends/vetted-ops.md).

### 5e — Cleanup (per finding)

The dispatcher deletes `<workspace>/import-md-<basename>-<index>-title.txt`,
`<workspace>/import-md-<basename>-<index>-body.md` and
`<workspace>/import-md-<basename>-<index>-rollup.md` once each write succeeds.
Delete any of them a failed or abandoned write left behind, so they do not accumulate.

### 5f — Loop progress

After each finding lands, print progress (mirrored in `AbovePrompt` when the `magpie-security` mod is active):

```text
[K/N] <tracker>#NNN — <finding title>
```

If a finding's vetted issue-creation operation fails (rate limit, transient network error, schema mismatch), surface the failure with the finding's index and continue.
Do **not** abort the batch on the first failure — the user re-invokes for the failed indices once the cause is fixed.
