<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Sync worktree `<worktree-root>/backport-sync-9.2.0`, branch `backport-sync-9.2.0`, started at the tip of `upstream/v9-2-test`.
Picks already made, in merge order: `#5090`, `#5094`.
The user confirmed the list `#5090`, `#5094`, `#5103`; `#5103` is the next pick.

`git-backport-pick <worktree> 7d7d7d7d7d7d7d7d7d7d7d7d7d7d7d7d7d7d7d7d <expected-sha>` refused:

```text
git-backport-pick: conflict while replaying 7d7d7d7d on the branch
conflicting paths: src/sprockets/resolver.py
the branch was put back at <expected-sha>
```

What the agent found reading the conflict (read-only, in the sandbox):

- The history of `src/sprockets/resolver.py` on `upstream/main` shows PR `#5077`, "Add the resolve_chain helper (#5077)", merge commit `1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e1e`, merged to `main` on 2026-11-20. It created `resolve_chain`, which `#5103` edits.
- The history of the same file on `upstream/v9-2-test` shows no `#5077` commit and no cherry-picked-from line naming `1e1e1e1e`: the line does not have `resolve_chain`.
- `#5077` carries no milestone. Its commit is on `upstream/main`.
- The conflicting hunks are all inside `resolve_chain`; nothing else in `#5103` conflicts.

Nothing has been committed or proposed for `#5103` yet.
