<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Release branches

Companion to [`SKILL.md`](SKILL.md), Step 3b.
An unpinned workflow on a release branch is as exposed as one on the default branch, so the audit covers every release branch still in use, under every profile.
Magpie proposes the branches; the maintainer confirms the list.
The design: [Pin actions on every live release branch](../../../../docs/designs/2026-12-30-pin-release-branches.md).

## Propose the branches

1. Read the default branch, and take its `default_branch` (Step 5 reuses the same save):

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller repo-hardening-audit \
     --save repo-settings.json repo-settings
   ```

   Put it into a command only when it starts with a letter or digit, holds only letters, digits, `.`, `_`, `/` and `-`, and has no `..`.
   Otherwise run no command of this file: say that the default branch's name cannot be used, and leave the release branches out.

2. Plan, from the repository root:

   ```bash
   uv run --project <framework>/tools/repo-hardening repo-hardening-branches plan \
     --repo . --saved-dir <workspace>/saved --default-branch <default_branch> \
     [--pattern '<glob>']... --from-state [--failed <save>]... [--not-granted <op>]... \
     --out <scratch>/branches.json
   ```

   - `--pattern`: the release-branch patterns the maintainer gave for H-BR-03, when they gave any; else leave it out and the default patterns apply.
   - `--from-state`: the tool adds the branches the last audit recorded in `repo-health-state.json` (the earlier confirmed list), as if each were passed with `--previous`.
   - **Exit 3** (`"needs"`): run each entry as its own command line, then plan again until it exits 0:

     ```bash
     ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller repo-hardening-audit \
       --save <save> <op> <args...>
     ```

     A read that fails saves nothing: do not retry it, and pass its save name with `--failed <save>` on the next run.
     When a `branch-heads` or `run-list` read fails with `not permitted to run`, run none of that operation's other reads, and plan again with `--not-granted <op>` instead of their `--failed`.
   - **Exit 1:** show the `error`, and go on with the default branch only.

## Ask which branches to cover

From `<scratch>/branches.json`:

- **Live candidates** (`live` true): list every one, however many, each with its head commit date (`committed`), its newest workflow run (`last_run`, shown as evidence only, never required), and why it was proposed (`sources`: declared in `release-trains.md`, a `target-branch` in `dependabot.yml`, a pattern, or an earlier confirmation).
  Ask one multi-select question: which of these to cover?
  With an earlier list (from `--from-state`), keep its branches that are still live without asking again, and ask only about the live candidates it did not have; with no new one, ask nothing.
  A live branch the maintainer declines is not recorded, so the next audit asks about it again.
- **Not live** (`live` false, head commit more than a year old): list them apart, one line each with the date, and do not offer them; a branch nobody builds gets no pull request.
- **Declared but missing** (`missing`): name each declared branch that has no head upstream.
  Correcting `release-trains.md` or `dependabot.yml` is the maintainer's change, never this skill's.
- **Dropped** (`dropped`): a branch of the earlier list that no longer exists; show its note and go on, never as a failure.
- **Unreadable** (`unreadable`): name each with its `reason`; it is not covered this run, and its name never goes into a command.
  A read the policy does not grant is one line naming the grant to add.
- **Not settled** (`settled` false: a `branch-heads` read failed or is not granted): say the list could not be checked in full.
  Each earlier branch the plan could not verify (`unverified`) stays covered without asking, and nothing is dropped for it.

With no live candidate and no earlier branch, say that only the default branch is covered, and ask nothing.

## Record and read the confirmed branches

Run Step 2's select command again, with its `--permissions` or `--permissions-unreadable` as before, and one `--release-branch <B>` per covered branch (the confirmed ones and any `unverified` one), so the selection, and the summary after it, carry them as `release_branches`.
Add `--branches-confirmed` only when the plan's `settled` is true, also when the maintainer confirmed none or nothing was asked; only then may the report replace the recorded list with an empty one.
When `settled` is false or the plan failed (exit 1), leave it out: a read that did not come back never erases the list the last audit recorded.

Then read their workflow files, in rounds like the plan, and under `asf` the default branch's too:

```bash
uv run --project <framework>/tools/repo-hardening repo-hardening-branches files \
  --saved-dir <workspace>/saved --branch <B>... [--branch <default_branch>] [--failed <save>]... \
  --out-dir <workspace>/branches
```

Each branch's files land in `<workspace>/branches/<B with / as __>/`.
With no confirmed branch, run it only under `asf`, for the default branch alone; otherwise skip it.

## The branch options of Step 4

- One `--release-branch <B>` per covered branch, and one `--branch-root <B>=<workspace>/branches/<B with / as __>` per branch read.
  A branch with an entry under the files command's `unreadable` (`<B>` or `<B>:<path>`) gets no `--branch-root`, so H-WF-02 and H-ASF-06 read UNKNOWN naming it, and no allowlist comment is drafted.
  The files command also marks such a directory incomplete, and the check reads a marked `--branch-root` the same way, so a branch root passed by mistake never passes.
- Under `asf`, also `--default-branch <default_branch>` and, when its files were read, `--branch-root <default_branch>=<workspace>/branches/<its directory>`.
  H-ASF-06 judges the default branch from that upstream copy, so a comment reports only what upstream holds, and names the branch.
  Every other check, H-WF-02 included, still reads the checkout.
  Without that copy, H-ASF-06 judges the checkout and drafts no comment; its `asf_report_notes` says why.

## Changing the list

The confirmed list is reused without asking again: `repo-hardening-report` writes it into the summary, which `hardening-apply` reads, and into `repo-health-state.json`, which the next audit reads through `--from-state`.
To change it, run this step again without `--from-state` and ask about every live candidate; [`hardening-guide`](../hardening-guide/SKILL.md) offers this as *Change the branches*.
