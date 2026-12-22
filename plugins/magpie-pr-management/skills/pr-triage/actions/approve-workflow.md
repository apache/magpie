<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `approve-workflow` — approve pending CI for a first-time contributor

Use the [action recording protocol](../recovery.md#action-recording-protocol) around every operation below; the parent action finishes only after all operations or its stop/error path.

**Inspect the diff first** — [`workflow-approval.md`](../workflow-approval.md) holds the protocol.
Only after the maintainer confirms the diff is not malicious, re-list the pending runs at action time (another maintainer may have approved since the sweep) and refresh the liveness read (`guard` checks the head against any saved copy, so a stale one reports a head move that never happened):

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save runs-head-<N>.json runs-at-head <head_sha>
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save liveness-<N>.json gql-pr-liveness <N>
uv run --project <framework>/tools/pr-management pr-management triage guard approve-workflow --pr <N> --head <head_sha> --saved-dir <workspace>/saved
```

- `proceed: true` → approve each id in `run_ids`:

  ```bash
  ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage workflow-approve <run_id>
  ```

  Only GitHub's HTTP 403 *"This workflow run is not waiting for approval"* calls for a full re-run.
  For any other error, including a policy refusal, surface it and stop for that run.

  ```bash
  ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage run-rerun <run_id>
  ```

  If the re-run reports *"already running"*, take no further action.
  If it is refused or fails, surface the error for that run; never retry it with plain `gh`.

- `proceed: false` with "already approved" → nothing to do; say so in one line, so the no-op is visible.

No note is posted: CI starting is what the contributor wanted.

## `flag-suspicious` — close all open PRs by the author

The heaviest action in the skill, for a diff with clear tampering indicators (secret exfiltration, CI pipeline changes, `.env` writes, curl-to-shell outside a legitimate tool update — the list is in [`workflow-approval.md`](../workflow-approval.md)).
The maintainer confirms **once for this author's whole set**, then it runs: this author's activity is being treated as a unit.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save author-<login>.json gql-pr-triage-author <login>
```

For every open PR in that file: render the `suspicious-changes` note ([`deliver-note.md`](deliver-note.md) step 1, action `flag-suspicious`), then

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-comment <M> <body_file>
```

Capture the comment receipt as in [the recording protocol](../recovery.md#action-recording-protocol).
If posting is refused, fails or cannot be confirmed, stop for this PR before closing or labelling it.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-close <M>
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label --caller pr-management-triage pr-add-label <M> "suspicious changes detected"
```

If the close is refused or fails, surface it and stop for this PR before labelling it; never retry it with plain `gh`.

The label goes through the vetted operation, so it passes the policy's `[values] upstream_labels` allowlist like every other label write: an unlisted value exits `5`. Collect this author's set's refusals into the run's single [unlisted-value question](../unlisted-value-ask.md) instead of asking on the spot — the question is asked once for the whole run, de-duplicated across every group, and only the values the maintainer adds are retried ([`interaction-loop.md`](../interaction-loop.md), one question per run); never retry with plain `gh`.

The note is short and non-accusatory: the action is the message, the note is the receipt.
