<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [skill-lock](#skill-lock)
  - [Prerequisites](#prerequisites)
  - [Where the lock lives](#where-the-lock-lives)
  - [Liveness](#liveness)
  - [CLI](#cli)
  - [Where it is installed](#where-it-is-installed)
  - [How skills use it](#how-skills-use-it)
  - [Tests](#tests)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# skill-lock

**Capability:** substrate:action-guard

**Harness:** agnostic

A per-skill **write lock** for the batch skills. A sweep's read and
classify phase has no side effects and may run concurrently with
anything. Its write phase (posting triage comments, stale nudges, labels,
closes) must not: two overlapping runs of the same skill over the same
repository post the same comment or label twice, and a doubled bot
comment is exactly what makes contributors distrust the bot. The write
phase takes this lock first; a second run finds it held, stops, and says
who holds it.

## Prerequisites

- **Runtime:** Python 3.14+ via `uv`; stdlib only.
- **CLIs:** none.
- **Credentials / auth:** none.
- **Network:** none; works entirely on local files.

## Where the lock lives

`<personal layer>/run/locks/<skill>@<owner>__<repo>.lock/`, where the
personal layer is this checkout's own `.apache-magpie-local/` in an adopted
project (in a linked worktree too, never the main checkout's, which the
worktree's sandbox may only read) and the git-directory home
(`<git-common-dir>/apache-magpie/`) otherwise. It is never inside the
working tree of an adopted project, so it can never be committed. In an
adopted project each worktree therefore has its own locks: runs from two
worktrees are not serialised, as for a worktree with its own personal layer
before.

The lock is scoped to **skill and repository**: `issue-triage` on
`apache/a` and on `apache/b` never contend, and `issue-triage` and
`issue-stale-sweep` on the same repository never contend either, because
they post different things.

## Liveness

The process that runs `acquire` is an `uv run` that exits at once, and the
skill run that owns the lock is an agent session with no stable pid, so
liveness is a **lease**: the owner record carries an expiry (`--ttl`,
default 7200 s) and the write phase is expected to finish well inside
it. An expired lock is stale and is taken over by the next `acquire`;
`renew` extends a long run; pass the `--token` from `acquire` so a run
whose lease was taken over cannot extend the new holder's lock. A
takeover renames the stale lock to a unique tombstone first, so when two
runs find the same stale lock only one of them acquires it. A caller that does have a stable pid (a shell
script) passes `--owner-pid`, and a dead pid on the same host also counts
as stale.

## CLI

Every command prints one JSON object.

```bash
uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock acquire <skill> --repo <owner/repo> [--ttl 7200] [--note "..."]
uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock renew   <skill> --repo <owner/repo> [--ttl 7200] [--token <t>]
uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock release <skill> --repo <owner/repo> [--token <t>] [--force]
uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock status  <skill> --repo <owner/repo>
uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock list
```

Exit codes for `acquire`:

| Exit | `status` | Meaning |
|---|---|---|
| 0 | `acquired` | Proceed. The result carries a `token`; pass it to `release`. |
| 3 | `already_running` | Another run holds the lock. Stop the write phase. The result carries the `holder` record (started, expires, note) and a `hint` with the `--force` release command for a run known to be dead. Not a failure of the sweep. |
| 2 | `error` | Could not create or read the lock; the result says why. |

`release` with `--token` refuses a non-matching holder (so a run never
releases a lock it did not take); without a token it releases
unconditionally, which is what the skill prose does at the end of its own
run. `--force` is the operator's override for a lock whose owner is known
to be gone before its lease expired.

`--root` names the project root explicitly; by default it is found from
the current directory (the nearest ancestor holding `.git`, `.svn` or
`.apache-magpie.lock`).

## Where it is installed

Skills run it as `uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock …` on every
marketplace install. It ships inside the always-installed `magpie-vetted-ops` plugin,
whose session hook copies it into the sandbox-readable copy of vetted-ops it keeps for
each installed version ([`vetted-op-checks`](../vetted-ops/README.md) starts from the same copy).
The sandbox cannot read `~/.claude/magpie/` or the plugin cache behind it, so the lock
cannot start from there; the hook still links `~/.claude/magpie/skill-lock` for skills of
an older version. The copy is sandbox-writable, which grants nothing to a command that
runs sandboxed. In a framework checkout or a pinned snapshot, skills use
`--from <framework>/tools/skill-lock`.
`--isolated` keeps uv out of its tool directory (`~/.local/share/uv/tools`),
which the sandbox may read but not write
([Host-only uv state](https://github.com/apache/magpie/blob/main/docs/setup/secure-agent-setup.md#host-only-uv-state));
without it a sandboxed call fails creating a temporary file there.
With it, the tool runs inside the sandbox and needs no exclusion: it touches only
uv's cache and the lock directory.

## How skills use it

The shared prose block [`tools/dev/blocks/write-lock-detail.md`](https://github.com/apache/magpie/blob/main/tools/dev/blocks/write-lock-detail.md)
is propagated into the write step of every batch skill that posts
(where that step sits in `SKILL.md`, as a sibling `write-lock.md` that the
[`write-lock.md`](https://github.com/apache/magpie/blob/main/tools/dev/blocks/write-lock.md) pointer block names):
`issue-triage`, `security-issue-triage`, `issue-stale-sweep`,
`pr-stale-sweep`, `pr-management-triage` and `good-first-issue-sweep`.
Read-only skills take no lock. The block says: acquire before the first
write, stop on `already_running` and show the holder, release after the
recap, and release in the stop-and-surface path too so a failed post never
leaves a lock behind for its lease length.

## Tests

```bash
uv run --directory tools/skill-lock --group dev pytest
```
