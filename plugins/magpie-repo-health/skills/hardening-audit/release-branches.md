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

2. Plan, from the repository root:

   ```bash
   uv run --project <framework>/tools/repo-hardening repo-hardening-branches plan \
     --repo . --saved-dir <workspace>/saved --default-branch <default_branch> \
     [--pattern '<glob>']... --from-state [--failed <save>]... --out <scratch>/branches.json
   ```

   - `--pattern`: the release-branch patterns the maintainer gave for H-BR-03, when they gave any; else leave it out and the default patterns apply.
   - `--from-state`: the tool adds the branches the last audit recorded in `repo-health-state.json` (the earlier confirmed list), as if each were passed with `--previous`.
   - **Exit 3** (`"needs"`): run each entry as its own command line, then plan again until it exits 0:

     ```bash
     ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller repo-hardening-audit \
       --save <save> <op> <args...>
     ```

     A read that fails saves nothing: do not retry it, and pass its save name with `--failed <save>` on the next run.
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
- **Unreadable** (`unreadable`): name each with its `reason`; it is not covered this run.

With no live candidate and no earlier branch, say that only the default branch is covered, and ask nothing.

## Record and read the confirmed branches

Run Step 2's select command again, with its `--permissions` or `--permissions-unreadable` as before, `--branches-confirmed`, and one `--release-branch <B>` per confirmed branch, so the selection, and the summary after it, carry them as `release_branches`.
Pass `--branches-confirmed` whenever this step settled the list, also when the maintainer confirmed none or nothing was asked; only then does the report replace the recorded list.
When the plan failed (exit 1), leave it out, and the list the last audit recorded stays as it was.

Then read their workflow files, in rounds like the plan:

```bash
uv run --project <framework>/tools/repo-hardening repo-hardening-branches files \
  --saved-dir <workspace>/saved --branch <B>... [--failed <save>]... --out-dir <workspace>/branches
```

Each branch's files land in `<workspace>/branches/<B with / as __>/`, which Step 4 passes as `--branch-root <B>=<that directory>`.
Step 4 also passes every confirmed branch as `--release-branch <B>`.
A branch listed under `unreadable` gets no `--branch-root`, so H-WF-02 and H-ASF-06 read UNKNOWN naming it, and no allowlist comment is drafted.
With no confirmed branch, skip this and pass no `--branch-root`.

## Changing the list

The confirmed list is reused without asking again: `repo-hardening-report` writes it into the summary, which `hardening-apply` reads, and into `repo-health-state.json`, which the next audit reads through `--from-state`.
To change it, run this step again without `--from-state` and ask about every live candidate; [`hardening-guide`](../hardening-guide/SKILL.md) offers this as *Change the branches*.
