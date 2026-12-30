<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Steps 3–4 — Build the branch, check it

Companion to [`SKILL.md`](SKILL.md).
Each vetted call is one proposal the user confirms, run from `<checkout>` (a `cd <checkout>` call first) with `<worktree>` as the path argument;
the command lines and what each refuses are in [`vetted-git-publish.md`](vetted-git-publish.md).

## Step 3 — Build the branch

1. **Start at the branch's upstream tip.**
   `git-fetch <checkout> <branch>` again, read the tip with `git rev-parse <upstream_remote>/<branch>` in the sandbox,
   and create the sync's worktree on a new branch there:
   `git-worktree-add <checkout> <worktree-root>/backport-sync-<milestone> backport-sync-<milestone> <tip-sha>`.
   `git-worktree-add` accepts the tip of a `fast_forward_bases` branch even though its harness files differ from `<default-branch>`'s.
2. **Pick each change in merge order**, prerequisites before the change that needs them.
   For each, read the branch's current full SHA (`git -C <worktree> rev-parse HEAD`), say **"Touch now"** when the user's key needs a touch
   ([the signing probe](../../../../docs/setup/secure-agent-setup.md#agent-side-never-blind-run-a-signing-commit) decides), then
   `git-backport-pick <worktree> <merge-sha> <expected-sha>`.
   It replays the squash-merge commit with `git cherry-pick -x`, keeps its author, and signs the new commit.
   A change the branch already has is reported, not picked: record it as left out (*already on the branch*) and carry on.
3. **Fixes the branch needs** (a test the line's older code fails, an import that moved) go in a commit of their own, after the pick that needs them,
   whose message says why: write the change in `<worktree>` in the sandbox, then Check, Stage and Commit as below.
   A fix to `.github/workflows/`, `.github/actions/`, `.asf.yaml` or a harness path cannot go in the sync:
   `git-fast-forward-pr` refuses a range with such a change unless it is a verified pick of the same upstream change.
   Stop, propose that fix as its own reviewed PR against `<branch>`, and continue the sync once it has landed (rebuild on the new tip).

### A pick that conflicts

`git-backport-pick` puts the branch back at `expected` and names the conflicting paths.

1. **Look for a missing prerequisite first.** When the conflict is on code an earlier `<default-branch>` change introduced,
   propose that change as a prerequisite ([Step 2](candidates.md#step-2--decide-what-goes-in)); on a yes, pick it, then retry this one.
2. **Otherwise make the change again in the sandbox.**
   Apply it to `<worktree>`'s files without committing:
   `git -C <worktree> cherry-pick -x --no-commit <merge-sha>` where the sandbox lets git write the worktree's index,
   else `git -C <worktree> diff --binary <merge-sha>^ <merge-sha>` into a file and `git -C <worktree> apply --reject` it, resolving each `.rej` hunk by hand.
   Show the user the resolution before it is committed.
   Never run `git cherry-pick --continue` or `git commit` in the sandbox.
3. **Commit it through the checks.**
   Write the paths file (`<workspace>/backport-sync-paths.txt`, every path the change touches) and run
   `uv run --project ~/.cache/apache-magpie/vetted-ops/current vetted-op-checks <worktree> <workspace>/backport-sync-paths.txt` in the sandbox;
   fix what it reports and run it again.
   Then `git-stage <worktree> <workspace>/backport-sync-paths.txt`, and, after **"Touch now"**, `git-commit <worktree> <workspace>/backport-sync-message.txt`.
   The message keeps the PR's own subject (with its `(#<N>)`) and body, one line on how the conflict was resolved,
   then `(cherry picked from commit <full merge-sha>)` as the last line of the body, just above the `Generated-by:` paragraph,
   which is the message's own last paragraph (`git-commit` takes no `--trailer`).
   Both `git-fast-forward-pr` and the `candidates` helper find the `cherry picked from commit` line anywhere in the message, so a later sync finds the change by it.
   A commit made this way has the user as its author, not the PR's: record the original author for the PR body (Step 5).

   ```text
   <PR subject> (#<N>)

   <PR body>

   Conflict in <paths> resolved for <branch>: <why>.
   (cherry picked from commit <full merge-sha>)

   Generated-by: <agent name and version>
   ```

   A conflict in a workflow, `.asf.yaml` or harness path cannot be resolved this way, since only a verified pick may change those paths on the fast-forward:
   leave the change out of this sync and propose it as its own reviewed backport PR.

### When the branch moves

When `<upstream_remote>/<branch>` has moved since the worktree started (a `git-fetch` shows a new tip, or the PR reports it out of date),
rebuild: a new worktree at the new tip, the same picks again, the checks again.
`git-rebase` cannot do it, since the new tip is not on `<default-branch>`.
Pushing the rebuilt branch over the fork's copy is a force-push leased on the fork's current SHA, and needs the user's approval.

## Step 4 — Check it

Run the project's own pre-PR checks in `<worktree>`, in the sandbox, against `<branch>` rather than `<default-branch>`.
In a repository that uses `prek` (as this framework does):

```bash
prek run --all-files --skip workspace-pytest
prek run workspace-pytest --from-ref <upstream_remote>/<branch> --to-ref HEAD
```

When a check fails, run the same check on `<upstream_remote>/<branch>` itself (a worktree at the tip, or the branch's own CI):
a failure the branch already has is reported, not fixed in the sync;
a failure the picks bring is fixed by a prerequisite or a fix commit (Step 3), and the checks run again.
Report every failure with the check, the path and whether the branch already has it.
