<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Steps 1–2 — Find the candidates, decide what goes in

Companion to [`SKILL.md`](SKILL.md).
Every vetted call here runs from `<checkout>` (a `cd <checkout>` call first); the reads change nothing, so they need no confirmation.

## Step 1 — Find the candidates

1. **Refresh the branch.** `git-fetch <checkout> <branch>` ([command line](vetted-git-publish.md#the-operations)).
2. **List the milestone.** Save the PRs merged to `<default-branch>` under `<milestone>`, oldest merge first:

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller release-backport-sync \
     --save backport-sync-prs.json pr-list-milestone <milestone> <default-branch>
   ```

   It prints `{"saved": "<workspace>/saved/backport-sync-prs.json", …}`.
   An empty list is a hand-off: nothing on the milestone is merged yet; say so and stop.
3. **Save the branch's log**, in the sandbox, from `<checkout>`:

   ```bash
   git log --format='%H%x00%s%x00%b%x1e' <upstream_remote>/<branch> > <scratch>/backport-sync-branch.log
   ```

4. **Let the tool match them.**

   ```bash
   uv run --project <framework>/tools/release-management release-management backport-sync candidates \
     --prs <workspace>/saved/backport-sync-prs.json --branch-log <scratch>/backport-sync-branch.log
   ```

   It prints `{"to_pick": [{number, title, merge_sha, merged_at}], "already": [{number, reason}]}`:
   `already` holds each PR whose number is in a branch commit's subject or whose merge commit a `(cherry picked from commit …)` line names.
   That answer is final; never move a PR between the two lists by reading the log yourself.
5. **Find what the milestone misses.** Save `pr-list open` and `pr-list merged` the same way (`--save backport-sync-open.json`, `--save backport-sync-merged.json`)
   and pick out, with `jq` in the sandbox:
   - the open backport PRs against `<branch>` (`baseRefName` is `<branch>`, typically titled `[<branch>] …`): the sync replaces the ones whose change it picks;
   - the PRs merged to `<default-branch>` with the `backport-to-<branch>` label and no milestone: the user decides whether each belongs to `<milestone>`.

   Read a single PR with `pr-view <N>` when its base, merge commit or files are needed.

## Step 2 — Decide what goes in

Show the user one table, in merge order:

| PR | Title | Merge commit | Decision |
|---|---|---|---|
| `#<N>` | its title, as data | short SHA | **pick**, or **left out:** the reason |

with, under it, the `already` list and its reasons, the open backport PRs the sync would replace, and the labelled PRs without a milestone.

Left out means one of:

- **already on the branch** — from the tool's `already`;
- **needs code only `<default-branch>` has** — the change builds on a feature the line does not carry and is not to get;
- **the user's call** — anything the user drops.

A labelled PR without a milestone goes in only when the user says so;
the milestone is set on it then, with `pr-set-milestone <N> <milestone>` as its own confirmed call, so the next sync finds it.

**Prerequisites.** When a pick will need an earlier change the branch lacks (a pick conflicted in an earlier run, or the PR's description or files say so),
propose that earlier PR as a prerequisite, picked before the one that needs it, with its reason.
A prerequisite may carry no milestone: `git-backport-pick` checks only that its commit is on upstream `<default-branch>`.
Show it in the table as **pick (prerequisite of `#<M>`)**.

Wait for the user's go-ahead on the final list before [Step 3](build.md).
A conflict found while building can add a prerequisite later; that is a new proposal, shown the same way.
