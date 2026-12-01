<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Sweeps across many skills

Companion to [`SKILL.md`](SKILL.md). Read it before running passes on several skills at once, or handing them to parallel agents.
Each rule below comes from the sweep that brought 19 of Magpie's 25 over-budget skills under the body budget.

**Isolate each worker.**

- One git worktree per agent, created from the latest upstream default branch.
  A fresh worktree can start at a stale fork `main`: check its base and rebase before the first edit.
- In a sandboxed session, rebase and switch through the vetted git operations (in the Magpie repository `vetted-op-git git-rebase`, `git-cherry-pick`, `git-switch-create`), never a plain `git rebase`, `git merge` or `git switch`.
  The sandbox keeps the harness files (`.claude/` skills and settings, the vetted-ops policy) read-only, so a plain one fails half-way whenever the new base changes one: git rewrites the other files, then stops with the branch and index still on the old commit.
- Never two agents, or an agent and the coordinator, in one checkout.
  Another session may be working in the main checkout with staged files, and a `git switch` there carries them onto the wrong branch.
- Never a bare `git stash`: the stash stack is shared by every worktree and session.
  Use a WIP commit, or a stash with a unique message applied by its SHA.

**Keep evaluation honest.**

- Run at most about three eval runners at once.
  Six concurrent agents overloaded the model CLI, and cases timed out at load or grading instead of failing on merit.
- Re-run a timed-out or errored case on its own before reading anything into it, and drop errored rows from the run journal.
- Each agent names its mutant copies with its own prefix and deletes only that prefix: one agent's `zz-*` cleanup once deleted every other agent's mutants mid-run.
- A baseline run that overlaps an agent's own edits is not a baseline: stop it and re-run it on the untouched files.

**Hand back, do not publish.**

- Each agent returns a patch, the before and after body and routine-run figures, the eval results, and the sentence list from [`rewrite.md`](rewrite.md) for any wording it drafted.
- The coordinator reads every sentence list against the base and restores what is missing, then rebases, runs the project's hooks and commits one branch per family.
  Agents stage nothing outside their worktree and commit nothing.

**Rebase the generated files, do not merge them.**
Counts and generated copies (in the Magpie repository `tools/skill-evals/README.md`, the per-family plugin copies, the run-history tables) conflict on every rebase.
Restore them to the new base, then let the hooks and generators rewrite them: `check-doc-sync` names each stale count.

**Read the stamp for what it is.**
In the Magpie repository the `measured_tokens` stamp counts the whole file; the budget counts the body without the pre-flight block.
Report the budget figure from `measure_skill.py`, or the size check's own counter.
