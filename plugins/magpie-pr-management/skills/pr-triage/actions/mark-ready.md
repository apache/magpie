<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `mark-ready` — add the ready-for-maintainer-review label

Use the [action recording protocol](../recovery.md#action-recording-protocol) around every operation below; the parent action finishes only after all operations or its stop/error path.

The label is the signal; no note is posted, except the ✅ flip when the PR carries a triage fold (`details.fold_flip`).

**Golden rule 1b: never mark ready while workflow approval is pending.** Read the live state, then guard:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save liveness-<N>.json gql-pr-liveness <N>
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save runs-head-<N>.json runs-at-head <head_sha>
uv run --project <framework>/tools/pr-management pr-management triage guard mark-ready --pr <N> --head <head_sha> --saved-dir <workspace>/saved
```

- `proceed: true` → apply the label:

  ```bash
  ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label --caller pr-management-triage pr-add-label <N> "ready for maintainer review"
  ```

  then, when `details.fold_flip` is set, deliver the ✅ note ([`deliver-note.md`](deliver-note.md), action `ready`), which also unassigns the author.
- `proceed: false` → do not label. Route by `reroute`: `pending_workflow_approval` → the [workflow-approval flow](approve-workflow.md); `draft` → the PR is conflicting, [row 9](../classifications/merge-conflict.md); `retry` → mergeability not computed yet, leave it for the next sweep; `reclassify` → the head moved, classify the PR again.

The agent-guard `mark-ready` guard enforces rule 1b again on the label write itself — on the vetted `pr-add-label` call as well as on the `gh pr edit --add-label` it runs, on `gh issue edit --add-label`, and on a `gh api` write to the pull request's labels.
It checks the repository the write actually reaches: `pr-add-label` writes to the policy's `[repos] upstream`, which is not the checkout when the operator triages another project, so the guard reads that policy rather than the local default remote.
The policy is the one the dispatcher would use: the committed policy wins over a personal layer, and a `--policy-from` checkout must be one the operator's own `operator-git.toml` lists — the guard checks that before it reads anything there, and stops the write when it cannot.
A label the policy's `[values] upstream_labels` does not list exits `5`: handle it with the [unlisted-value ask](../unlisted-value-ask.md), not by retrying around it.
Any other refusal exits `3`.
The usual cause is an approved policy copy older than the policy that grants `pr-add-label` to this caller: stop the label action, run `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read approval-status`, and when it reports `"approved": false` give the user the re-approval `cp` from [the prerequisites](../prerequisites.md#1c-the-vetted-ops-policy-is-approved-non-blocking).
Never retry with another `--caller`, and never fall back to `gh pr edit`.
If the label does not exist on the repo, stop and surface it: this action's sole purpose is the label, so there is no graceful degradation.
