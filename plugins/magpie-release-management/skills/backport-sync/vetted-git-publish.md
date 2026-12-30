<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Publishing through `vetted-op-git`

Companion to [`SKILL.md`](SKILL.md).
The operations a sync runs, with what each refuses, then the generic publishing steps (generated shared block, byte-identical copy).

The generic block lists more than a sync uses, and the `release-backport-sync` grant lacks those on purpose:
the sync picks with `git-backport-pick`, never `git-cherry-pick`; a rebuild starts again from the line's tip, so it never rebases, syncs or switches;
it uses one worktree; and it opens its PR against `<branch>` in the browser (`gh pr create --web`), never through `git-pr-create`, and labels nothing.

## The operations

Run each from `<checkout>`'s directory (a separate `cd <checkout>` call first), never from inside `<worktree>`:
the policy is found from the working directory, and the release branch's own copy of it is older than the approved one.
Each is one call the user confirms; the reads (`vetted-op-read`) change nothing and need no confirmation.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller release-backport-sync [--save <name>.json] <read> <param> …
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller release-backport-sync <operation> <param> …
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller release-backport-sync <write> <param> …
```

| Step | Call | Refuses when |
|---|---|---|
| 1 | read `pr-list-milestone <milestone> <default-branch>` | `<milestone>` is not in `[values] milestones` / `milestones_patterns` |
| 1, 5 | reads `pr-list <state>`, `pr-view <N>`, `pr-checks <N>` | `<state>` is not in `[values] pr_states` |
| 1, 3 | `git-fetch <checkout> <branch>` | — (it fetches from the policy's upstream URL, never a configured remote) |
| 3 | `git-worktree-add <checkout> <worktree-root>/backport-sync-<milestone> backport-sync-<milestone> <tip-sha>` | the path is not directly inside a `worktree_roots` directory; `<tip-sha>` is not the upstream tip of a `fast_forward_bases` branch (or reaching it) while its harness files differ from `<default-branch>`'s |
| 3 | `git-backport-pick <worktree> <merge-sha> <expected-sha>` (**"Touch now"** first) | the commit is a merge, or not reached from upstream `<default-branch>` as just fetched; the branch is protected, dirty or not at `<expected-sha>`; a harness path ends up other than the commit has it. A conflict puts the branch back at `<expected-sha>` and names the paths; a change the branch has is reported |
| 3 | `uv run --project ~/.cache/apache-magpie/vetted-ops/current vetted-op-checks <worktree> <workspace>/<paths-file>`, in the sandbox | a hook fails: fix it and run it again |
| 3 | `git-stage <worktree> <workspace>/<paths-file>` | a path is a directory, outside the worktree, an ignored new file or a `.env` file |
| 3 | `git-commit <worktree> <workspace>/<message-file>` (**"Touch now"** first) | the checks did not pass every staged path with the content staged; the branch is protected. It takes no `--trailer`: the `Generated-by:` trailer is the message file's last paragraph |
| 5 | `git-push-branch <worktree> backport-sync-<milestone> fork backport-sync-<milestone> new\|<pushed-sha>` | the fork branch is not at the last `<pushed-sha>` (`new` for a first push) |
| 5 | write `pr-set-milestone <N> <milestone>` | `<milestone>` is not in `[values]` |
| 6 | `git-fast-forward-pr <checkout> <N> <pushed-sha>` | the PR is not open against upstream, its base matches no `fast_forward_bases` glob, its head is not `<pushed-sha>`, the base's tip is not an ancestor; a commit in the range is a merge, unsigned or signed by a key the user does not trust; a commit that is not a verified pick of the same upstream change touches `.github/workflows/`, `.github/actions/`, `.asf.yaml` or a harness path; a required check of the base is missing, pending, failing, neutral or skipped, or the base requires none |
| 6 | writes `pr-comment <N> <workspace>/<body-file>`, then `pr-close <N>` | the body file is outside the workspace |
| 6 | `git-worktree-remove <worktree>` | the worktree has local changes |
| 6 | `git-delete-fork-branch <checkout> backport-sync-<milestone> <pushed-sha>` | the forge does not report a merged PR with that branch at `<pushed-sha>` as its head |

**A refusal for the policy itself** — `not permitted to run`, a value outside `[values]`, a base outside `fast_forward_bases` — stops the run:
name the line the policy lacks (the `release-backport-sync` grant in `[callers]`, the value, the glob) for a reviewed PR to the policy.
Never edit the policy, and never retry with another skill's `--caller`.
**"Touch now"** goes before a signing call when [the signing probe](../../../../docs/setup/secure-agent-setup.md#agent-side-never-blind-run-a-signing-commit) says the user's key needs a touch.
A milestone write that exits `5` follows [`unlisted-value-ask.md`](unlisted-value-ask.md).
`git-pr-create` is not used: it opens a PR only against the policy's `pr_base`, so the sync PR opens with `gh pr create --web` ([Step 5](open-and-land.md#step-5--open-the-pr)).

The block's **Fallback** paragraph below does not apply to this skill.
No `[git]` values, no approved policy, or a refusal of the caller stops the run.
The skill never hands over `git`, push or fast-forward commands; opening the PR is the one step that uses `gh pr create --web`.

<!-- BEGIN MAGPIE BLOCK: vetted-git-publish — generated from tools/dev/blocks/vetted-git-publish.md -->

**Publishing through `vetted-op-git`.** The git steps between a change and an
open pull request run as vetted operations outside the sandbox, never as raw
`git` or `gh` commands. Each call is a write the user confirms, one call at a
time; nothing here runs unattended. Launch every call with the literal `~`
path, which is the only spelling agent-guard accepts:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller release-backport-sync <operation> <param> …
```

The policy is found from the working directory, so run the calls from the
directory whose vetted-ops policy names the target repository as `[repos]
upstream`. Where your clones, worktrees and fork are comes from your own
`~/.config/apache-magpie/vetted-ops/operator-git.toml` (one table per
upstream repository), laid over the policy's `[git]` table; `vetted-op-git
policy` prints the effective values. `<checkout>` is a main checkout its
`checkouts` lists, and `<worktree>` is that checkout or one of its linked
worktrees. The paths file,
commit message and pull-request body are files you write into `<workspace>`
first; the operation reads exactly that file.

| Step | Operation |
|---|---|
| Refresh the base | `git-fetch <checkout> <base>`, into `refs/remotes/<upstream_remote>/<base>` |
| Branch in a new worktree | `git-worktree-add <checkout> <path> <branch> <start-sha>`: `<path>` sits directly inside a `[git] worktree_roots` directory, `<start-sha>` is the full SHA of `<upstream_remote>/<base>` (`git rev-parse` in the sandbox) |
| Branch in the main checkout | `git-switch-create <checkout> <branch>`: a new branch at upstream's `<base>` as its URL reports it now, switched to with `git-switch`'s checks (clean tree only); `git-switch <checkout> <branch>` goes back to an existing one |
| Move an existing worktree | `git-worktree-sync <worktree> <commit-sha>` (clean worktree only) |
| Rebase onto the refreshed base | `git-rebase <worktree> <onto-sha> <expected-sha>`: `<onto-sha>` is the full SHA of `<upstream_remote>/<base>` (it must be on the policy's `pr_base`, which the operation fetches again itself), `<expected-sha>` the branch's current full SHA; a branch with merge commits is refused; it re-signs per your global git configuration, and on a conflict it aborts and names the paths |
| Finish a rebase that conflicted | start a new branch on the refreshed base (`git-switch-create`, or `git-worktree-add` at `<onto-sha>`), then `git-cherry-pick <worktree> <commit-sha> <expected-sha>` for each of your commits in order, `<expected-sha>` the new branch's current tip; the one that conflicts aborts and is named: make that change again in the sandbox and commit it (Stage, Check, Commit below), then carry on with the next |
| Stage | `git-stage <worktree> <workspace>/<paths-file>`: the intended relative paths, one per line, never everything |
| Check | `uv run --project ~/.cache/apache-magpie/vetted-ops/current vetted-op-checks <worktree> <workspace>/<paths-file>`, inside the sandbox (it is never excluded from it, and it starts from this readable copy because the sandbox cannot read `~/.claude/magpie/`; never `uvx --from`, which writes uv's tool directory, read-only to the sandbox; in a framework checkout or a pinned snapshot, `uv run --project <framework>/tools/vetted-ops vetted-op-checks …`): runs the hooks on those paths and records the content they passed; fix what it reports and run it again |
| Commit | `git-commit <worktree> <workspace>/<message-file>`: refused unless the check passed every staged path with the content it is staged with; the operation takes no `--trailer`, so the attribution trailer is the message file's last paragraph |
| Push | `git-push-branch <worktree> <branch> fork <branch> <expected>`, after `prek run --hook-stage pre-push --from-ref <upstream_remote>/<base> --to-ref <branch>` passes in the sandbox; `<expected>` is `new` for a first push, else the remote branch's current full SHA, so a branch someone else moved is never overwritten |
| Open the pull request | `git-pr-create <worktree> <branch> "<title>" <workspace>/<body-file>`: from the policy's fork against its `pr_base`, as a ready (not draft) pull request; show the user the exact title and body first |
| Label it | `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller release-backport-sync pr-add-label <N> <label>`, once per label, from the sandbox: `<N>` is the number `git-pr-create` printed, and `<label>` one the policy's `[values] upstream_labels` lists by name; pick them from the repository's own taxonomy and show them with the title and body |
| Clean up after merge | `git-worktree-remove <worktree>` (no local changes only; for several, `git-worktree-remove-batch <workspace>/<list-file>` with one path per line, where the policy grants it), then `git-delete-fork-branch <checkout> <branch> <head-sha>` for the branch on your fork: refused unless the forge reports the pull request merged with that branch at `<head-sha>` as its head |

**Fallback.** When no `[git]` values are configured for this project (the
operation refuses with *"no [git] values for <repository>"*; point the user
at the `["<repository>"]` table their `operator-git.toml` lacks), or there is
no approved policy, hand the user the equivalent `git` and
`gh pr create --web` commands to run themselves, as before. When it
refuses the caller (`not permitted to run`), name the `git-*` grant
`release-backport-sync` needs in the policy's `[callers]` table and hand over the
same commands; never retry with another skill's `--caller`. When
`pr-add-label` exits `5` (a label `[values] upstream_labels` does not list),
follow [unlisted-value-ask.md](unlisted-value-ask.md). What the
operations do not cover keeps its current route: a draft pull request or a
base other than `pr_base` opens with `gh pr create --web`, which the user
submits from the browser, and a push to a repository other than the
policy's upstream and fork is a command the user runs.

<!-- END MAGPIE BLOCK: vetted-git-publish -->
