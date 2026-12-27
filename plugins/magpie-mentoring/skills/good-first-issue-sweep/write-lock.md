<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Write lock

Companion to [`SKILL.md`](SKILL.md). The lock its write step takes before the first post (generated shared block, byte-identical copy).

<!-- BEGIN MAGPIE BLOCK: write-lock-detail — generated from tools/dev/blocks/write-lock-detail.md -->

**Write lock (one write phase per skill per repository).** The skill's read
and classify steps have no side effects and may overlap with any other
run. Posting does: two overlapping runs of this skill over the same
repository post the same comment or label twice, which is what makes
contributors distrust the bot. So before the first write of the write step,
take the skill's write lock:

```bash
uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock acquire good-first-issue-sweep --repo <upstream> --note "<selector or pool summary>"
```

The lock runs inside the sandbox, which cannot read `~/.claude/magpie/`, so it
starts from the readable copy the `magpie-vetted-ops` plugin keeps. In a
framework checkout or a pinned snapshot, name that tree's own `tools/skill-lock`
after `--from` instead, here and in the release below.

- Exit `0` (`status: acquired`): proceed. Keep the `token` from the JSON
  result for the release below. Then, **just before each write, re-read
  that item** and skip it if this skill's marker (its proposal comment or
  label) landed after your classify read: a run that classified before
  another run posted can reach its write step after that run released
  the lock. List skipped items in the recap as already handled.
- Exit `3` (`status: already_running`): **stop here and post nothing.**
  Show the maintainer the `holder` record (started, expires, note) and
  say this is not a failure of the sweep: another run of this skill is
  writing to the same repository. If the maintainer knows that run is
  dead, they clear it with the `--force` command in the result's `hint`
  and re-run this step; never clear it on your own.
- Exit `2`: report the error and stop.

Release it after the recap, and **also on the stop-and-surface path** when
a post fails, so a failed run never leaves the lock held for its lease:

```bash
uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock release good-first-issue-sweep --repo <upstream> --token <token>
```

The lock is scoped to this skill and `<upstream>` only; other skills and
other repositories never contend. It lives under `run/locks/` in this
checkout's own personal layer in an adopted project (in the git directory,
shared by every worktree, otherwise), never in the working tree, so it
serialises runs from one checkout only. Runs from another worktree of an
adopted project, another clone or another machine are not serialised; the re-read before each write narrows that window but does
not close it. Details and exit codes:
[`tools/skill-lock/README.md`](../../../../tools/skill-lock/README.md).

<!-- END MAGPIE BLOCK: write-lock-detail -->
