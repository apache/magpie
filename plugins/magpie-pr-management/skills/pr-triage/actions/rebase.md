<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `rebase` — update the PR branch with its base

Use the [action recording protocol](../recovery.md#action-recording-protocol) around every operation below; the parent action finishes only after all operations or its stop/error path.

Never on a conflicting PR: GitHub's update-branch side-merges the base and refuses on conflicts, returning 422.
Guard on the live state:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save liveness-<N>.json gql-pr-liveness <N>
uv run --project <framework>/tools/pr-management pr-management triage guard rebase --pr <N> --head <head_sha> --saved-dir <workspace>/saved
```

- `proceed: true`:

  ```bash
  ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-update-branch <N>
  ```

  On a policy refusal, surface it and stop this action.
  If GitHub returns 422 after the guard, surface the conflict and route the PR to `draft` without retrying.
  The dispatcher's exit code alone does not establish a conflict.
- `proceed: false` → `draft` when conflicting, `retry` when mergeability is not computed yet.

No note is posted; the contributor sees the update on their PR.
