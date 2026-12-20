<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-fix — commit and push to the fork (Step 8)

## Step 8 — Commit and push to the fork

On the `patch-then-commit` flow, [share the patch privately](subversion-flow.md#step-8-subversion--share-the-patch-privately) instead, and commit only through [the publication gate](subversion-flow.md#step-9-subversion--commit-once-the-team-clears-publication).

After the user confirms the diff, run these as the vetted operations in [vetted-git-publish.md](vetted-git-publish.md) (`--caller security-issue-fix`), each confirmed by the user; that file also says what to hand the user when no `[git]` values are configured for this project:

1. Stage only the intentional changes: write their paths to a `<workspace>` file and run `git-stage` (never everything in the worktree).
2. Commit with the agreed message from 5c through `git-commit`, after `prek run --files <paths>` passes.
   The message file ends with the trailer the repository's commit-attribution convention names, resolved per [`commit-attribution.md`](../../../../docs/setup/commit-attribution.md)
   (`Generated-by:` by default), as its own last paragraph.
3. Pick up anything that landed meanwhile: `git-fetch <checkout> <base-branch>`.
   When the base moved and the branch no longer applies cleanly, rebase it in a scratch clone (the golden rule above), then `git-worktree-sync` the worktree to the rebased commit.
4. Push the branch to the **user's fork**, never to `<upstream>` directly: `git-push-branch <worktree> <branch-name> fork <branch-name> new` after the pre-push checks pass.
   Re-pushing an updated branch passes the remote branch's current SHA instead of `new`, and only with the user's explicit approval.
