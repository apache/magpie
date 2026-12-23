<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Posting and close calls

Companion to [`SKILL.md`](SKILL.md). How to post confirmed proposal
comments (Step 6) and execute the two-step close.

<!-- BEGIN MAGPIE BLOCK: write-lock-detail — generated from tools/dev/blocks/write-lock-detail.md -->

**Write lock (one write phase per skill per repository).** The skill's read
and classify steps have no side effects and may overlap with any other
run. Posting does: two overlapping runs of this skill over the same
repository post the same comment or label twice, which is what makes
contributors distrust the bot. So before the first write of the write step,
take the skill's write lock:

```bash
uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock acquire issue-stale-sweep --repo <upstream> --note "<selector or pool summary>"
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
uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock release issue-stale-sweep --repo <upstream> --token <token>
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

Post **one comment per confirmed proposal, sequentially**.
Before posting, check for bare maintainer names per
[AGENTS.md](../../../../AGENTS.md#mentioning-project-maintainers-and-security-team-members).
If replacing a name with its `@`-handle changes the approved text, show the revision and repeat Step 5.
Use the file-writing tool for the confirmed body so that shell expansions in issue text stay literal.

For **GitHub Issues**, read `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read policy` once before posting.
If its `upstream_repo`, `<upstream>` and `<issue-tracker-project>` do not all name the same repository, release the lock and stop.
Use the policy's absolute `workspace` as `<workspace>` and create a private directory for this sweep with `mktemp -d "<workspace>/issue-stale-sweep.XXXXXXXX"`.
For each nudge or pre-close notice, write the approved text unchanged to `<N>.md` in that directory.
Use its absolute path as `<body_file>` (quote it if needed) and the issue number without a leading `#` as `<N>`.
The dispatcher deletes the file on success.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller issue-stale-sweep repo-issue-comment <N> <body_file>
```

For other trackers, write the body to `$TMPDIR/stale-sweep-<N>.md`.

- **JIRA**: REST POST to
  `<issue-tracker>/rest/api/2/issue/<KEY>/comment` with the body in
  the request payload.
- **Other trackers**: project-specific; the recipe lives in
  [`<project-config>/issue-tracker-config.md`](../../../magpie-setup/templates/issue-tracker-config.md).

After each successful post, capture the returned comment URL for the Step 7 recap.

For **`CLOSE-STALE` only**, ask for a **second explicit confirmation for this issue** after its notice has posted, even after `all` in Step 5.
If declined, leave the issue open and keep the notice.
If confirmed, re-read the issue before closing.
Identify this run's own notice by its URL so it does not trigger the duplicate check above.
Skip the close if another sweep intervened, the reporter replied or the issue is already closed.

For **GitHub Issues**, run

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller issue-stale-sweep repo-issue-close <N> "not planned"
```

For **JIRA**, transition the issue to the project's *"Won't Do"* / *"Stale"* status per `<project-config>/issue-tracker-config.md`.

On a preparation failure, refusal, failed write or uncertain delivery, **stop immediately**, report the affected issue and release the lock.
Never retry automatically or fall back to a direct GitHub write.
Before the user reruns the remaining items with the `NN,...` selector, verify the issue state and comments.
Never repost a delivered notice after a failed close.
