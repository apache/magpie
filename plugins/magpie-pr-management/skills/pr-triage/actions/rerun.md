<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `rerun` — rerun the failed CI jobs

Use the [action recording protocol](../recovery.md#action-recording-protocol) around every operation below; the parent action finishes only after all operations or its stop/error path.

Refresh the liveness read with the runs: `guard` checks the head against any saved copy, so a stale one reports a head move that never happened.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save runs-head-<N>.json runs-at-head <head_sha>
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save liveness-<N>.json gql-pr-liveness <N>
uv run --project <framework>/tools/pr-management pr-management triage guard rerun --pr <N> --head <head_sha> --saved-dir <workspace>/saved
```

- `rerun_failed` → rerun only the failed jobs of each run (`run-rerun` reruns the whole workflow — expensive and unnecessary):

  ```bash
  ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage run-rerun-failed <run_id>
  ```

  If the operation is refused or fails, report the error for that run.
  Never switch to a full rerun on failure.

- `cancel_and_rerun` → nothing completed-and-failed to rerun; restart the in-progress runs, which discards their current work:

  ```bash
  gh run cancel <run_id> --repo <upstream>
  ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage run-rerun <run_id>
  ```

  If the rerun is refused or fails, report the error for that run; never retry it with plain `gh`.

- `proceed: false` → no runs at the head: tell the maintainer the PR may need a push or a rebase to re-trigger CI, and propose [`rebase`](rebase.md) next time.

No note is posted.
