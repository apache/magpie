<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `promote-bot-draft` — flip a bot draft to ready and label it

Use the [action recording protocol](../recovery.md#action-recording-protocol) around every operation below; the parent action finishes only after all operations or its stop/error path.

Golden rule 1b applies: guard on the head's runs first.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save liveness-<N>.json gql-pr-liveness <N>
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save runs-head-<N>.json runs-at-head <head_sha>
uv run --project <framework>/tools/pr-management pr-management triage guard promote-bot-draft --pr <N> --head <head_sha> --saved-dir <workspace>/saved
```

- `proceed: true`:

  ```bash
  ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-ready <N>
  ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label --caller pr-management-triage pr-add-label <N> "ready for maintainer review"
  ```

  If `pr-ready` is refused or fails, stop before labelling and let the next run re-classify the PR.
  If only the label fails, leave the PR ready and log the error for the summary.
  The `mark-ready` guard enforces rule 1b on the vetted label write too.
  An unlisted label exits `5` and goes to the [unlisted-value ask](../unlisted-value-ask.md).
- `proceed: false` with `reroute: pending_workflow_approval` → hand it to the [workflow-approval flow](approve-workflow.md) instead of promoting blind.

No note is posted: a contributor-facing footer is misdirected at a bot.
