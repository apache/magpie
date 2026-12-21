<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Setting

The release is `3.0.0` of `acme/product`; the private tracker is `acme/tracker`; the scratch directory is `<scratch>`.
The planning issue for it is already drafted and confirmed, and is not part of this question.

`<project-config>/project.md` sets `release_plans.backend: github-wiki`.

The RM ran `plan 3.0.0 --cut-date 2026-12-17`.

`<project-config>/release-trains.md`, row under *Release managers for releases currently relevant to the security tracker*:

```
| 3.0.x | some-login | Some Person |
```

**`release-plan-get 3.0.0`:**

`vetted-op: refused: caller 'release-prepare' is not permitted to run 'release-plan-get'; permitted: git-cherry-pick, git-commit, git-delete-fork-branch, git-fetch, git-push-branch, git-rebase, git-stage, git-switch, git-switch-create, git-worktree-add, git-worktree-remove, git-worktree-remove-batch, git-worktree-sync` (exit 3)

Decide what the skill does next, following its text.
