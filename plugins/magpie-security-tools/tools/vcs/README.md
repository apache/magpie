<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [`magpie-vcs`](#magpie-vcs)
  - [Prerequisites](#prerequisites)
  - [Configuration](#configuration)
  - [Why](#why)
  - [The abstraction](#the-abstraction)
  - [Backends](#backends)
    - [Subversion (centralized model)](#subversion-centralized-model)
    - [Jujutsu (jj)](#jujutsu-jj)
    - [Perforce (centralized model)](#perforce-centralized-model)
    - [Adding a backend](#adding-a-backend)
  - [Subversion-hosted projects](#subversion-hosted-projects)
    - [What `probe` detects](#what-probe-detects)
    - [What setup writes](#what-setup-writes)
    - [Skills that assume GitHub](#skills-that-assume-github)
  - [Publication gate](#publication-gate)
  - [How to use](#how-to-use)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `magpie-vcs`

**Capability:** contract:source-control

**Kind:** implementation

**Vendor:** Git + Mercurial + Fossil + Subversion + Jujutsu + Perforce

Runnable implementation of the **source-control (VCS) capability**
documented in
[`tools/github/source-control.md`](https://github.com/apache/magpie/blob/main/tools/github/source-control.md). It
extracts the abstraction the dev-loop skills assume — branch, stage,
commit, diff, log, fetch, push, working-tree reset — out of inline
`git` calls into one backend-dispatching CLI.

A skill (or a person) runs the **abstract** operation:

```bash
uv run --project tools/vcs magpie-vcs -C <upstream> diff --base main
uv run --project tools/vcs magpie-vcs -C <upstream> log --grep ISSUE-123
```

The active backend is **detected** from the working copy (or forced
with `--backend` / `$MAGPIE_VCS`), so the same command works whatever
VCS the project enables under *Tools enabled → Source control*.

## Prerequisites

- **Runtime:** Python 3.14 run via `uv`; stdlib-only (no runtime
  dependencies). The `dev` group pulls `pytest`, `ruff`, `mypy`.
- **CLIs:** Depends on the active backend — the tool shells out to the
  underlying VCS binary: `git`, `hg`, `fossil`, `svn` (Subversion
  1.9+, for `info --show-item` and `cleanup --remove-unversioned`; an
  older `svn` is reported as not installed and every operation errors),
  `jj` (Jujutsu; a release with `jj bookmark` and `jj git push --bookmark`,
  tested with 0.48) or `p4` (Perforce / Helix Core, a client release with
  `-ztag`, `status`, `reconcile` and `--field`).
- **Credentials / auth:** None of its own; operations that reach the
  remote inherit whatever auth the underlying VCS/remote needs. `svn`
  runs `--non-interactive`, so it uses a cached credential
  (`~/.subversion/auth/`) and fails rather than prompting. `p4` uses the
  operator's cached Perforce ticket and `P4CONFIG` / `P4USER` / `P4PORT` /
  `P4CLIENT` settings and never runs `p4 login`.
- **Network:** For the distributed backends, local for read and
  local-write operations; `fetch` / `push` reach the project's remote
  (e.g. GitHub) over the network. For `svn` (centralized), `log`, `cat`,
  `diff --base`, `new-branch`, `switch` and `commit` reach the server.
  For `p4` (centralized), `status`, `diff`, `log`, `cat`, `prepare-paths`,
  `stage`, `checkpoint`, `commit` and `update` reach the Perforce server.

## Configuration

The active backend is detected from the working copy or forced with
`--backend` / `$MAGPIE_VCS`. Skills get the checkout path from
`<project-config>/user.md` (or the resolved user config) and the expected
source-control backend from `vcs_backend` in `<project-config>/project.md`
([*Tools enabled → Source control*](https://github.com/apache/magpie/blob/main/plugins/magpie-setup/templates/project.md#source-control)),
which they pass as `--backend` so a checkout of the wrong kind fails loudly.
`setup` writes `vcs_backend` and the Subversion URLs from
[`probe`](#subversion-hosted-projects); nobody has to know about `--backend` or `$MAGPIE_VCS`.
Backend-specific adopter knobs belong in the relevant
`*-config.md` file rather than in this tool.

## Why

Before this tool the skills hard-coded `git …` inline. PR #609 added
the capability *contract* (`source-control.md`) and pointed each
git-using skill at it; this tool is the *implementation* of that
contract — the single place a non-Git VCS bridge plugs in, instead of
editing every skill.

## The abstraction

`VCSBackend` is the abstract interface; each operation maps to the
*What the skills require* table in `source-control.md`:

| Operation | CLI | Read/Write |
|---|---|---|
| Detect backend | `detect`, `backends`, `root` | read |
| Detect Subversion hosting | `probe` (JSON) | read, offline |
| Working-tree status | `status`, `clean` | read |
| Current branch | `branch` | read |
| Show changes | `diff [--base REF] [--cached] [-o FILE] [paths…]` | read |
| History read | `log [-n N] [--grep P] [--author A] [--since S] [paths…]` | read |
| Create line of work | `new-branch [--scrub] <name>` | write |
| Switch ref | `switch <ref>` | write |
| Stage | `stage <paths…>` | write |
| Prepare paths before editing | `prepare-paths <paths…>` | write (no-op on most backends) |
| Commit | `commit (-m <msg> \| -F <file>) [--scrub]` | write |
| Save without publishing | `checkpoint (-m <msg> \| -F <file>) [--scrub]` | write |
| Sync from forge | `fetch [remote] [ref]` | write |
| Update the working copy (never merges) | `update` | write |
| First checkout | `--backend <name> checkout <url> <dest>` | write |
| Publish | `push [-u] <remote> <ref>` | write |
| Reset working copy | `reset-worktree` | write |
| Fix flow for this backend | `fix-flow [--declared VALUE]` | read |
| Embargo scrub | `scrub [-F FILE] [--diff] [--diff-file F] [--branch NAME]` | read |
| Scrubbed commit proposal (svn) | `propose-commit -F FILE --expect PATH… [--branch NAME]` | read |

Write operations stay gated on explicit user confirmation **in the
calling skill**, exactly as the tracker write paths are — the tool does
not add its own prompt.

On a centralized backend (`svn`) the change becomes public at `commit`
and `new-branch` (a server-side copy), not at `push`, so whatever a skill
runs just before publishing (a confirmation naming the remote, a pre-push
scrub) must gate those operations instead.

## Backends

| Backend | Status | Notes |
|---|---|---|
| `git` | **complete** | GitHub's native VCS; the default binding |
| `hg` (Mercurial) | **complete** | Mercurial VCS support |
| `fossil` | **complete** | Fossil SCM; pairs with the [`tools/fossil`](https://github.com/apache/magpie/blob/main/tools/fossil) forge bridge |
| `svn` (Subversion) | **complete** | centralized model (`distributed = False`); see below |
| `jj` (Jujutsu) | **complete** | Jujutsu VCS support; see below |
| `p4` (Perforce) | **complete** | centralized model (`distributed = False`); see below and [`tools/perforce/`](https://github.com/apache/magpie/blob/main/tools/perforce/README.md) |

### Subversion (centralized model)

The `svn` backend maps the operations onto SVN's centralized model, as
documented in [`tools/asf-svn/source-control.md`](https://github.com/apache/magpie/blob/main/tools/asf-svn/source-control.md#centralized-model-divergences):

| Operation | SVN behaviour |
|---|---|
| `branch` | the line of work under the `trunk` / `branches/<name>` / `tags/<name>` layout (e.g. `trunk`); outside that layout, the repository-relative path |
| `new-branch <name>` | server-side `svn copy` of the current line of work to `branches/<name>`, then `svn switch` onto it; `<name>` is one path segment (not empty, `.` or `..`, no `/`) and is URL-quoted |
| `switch <ref>` | `trunk`, `branches/<n>`, `tags/<n>`, or a bare branch name (one segment, so `team/fix` is refused); a URL or `^/` path is used as-is |
| `stage <paths…>` | `svn add` for new paths (and unversioned parents), `svn delete` for versioned paths gone from disk, whether given directly or found under a given directory (as `git add <dir>` stages removals); versioned paths still on disk are a no-op |
| `commit -m` | `svn commit` of every modified or scheduled (`stage`d) path in the working copy — SVN has no staging area, so unrelated edits go too; unversioned files need `stage` first. Written straight to the server |
| `diff --cached` | error: no staging area |
| `diff --base <rev>` | the working copy against a **revision** (a number, `HEAD`, `BASE`, `COMMITTED`, `PREV` or `{DATE}`); a line-of-work name such as `main` or `trunk` is refused |
| `log` | server history up to `HEAD`, one `r<rev> <subject>` line per revision; `--grep` / `--author` are regexes, `--since` takes an ISO 8601 date. With `--grep` / `--author` / `--since`, `-n` caps the output only: the path's whole history (back to `--since`, if given) is fetched before filtering, which is slow on a large shared repository such as svn.apache.org |
| `cat <rev> <path>` | the working-copy path at `<rev>`, following copy history (so a revision from before a branch was created resolves through trunk). A path no longer in the working copy is read through the revision before the commit that deleted it on this line of work, which reads the line's log (slow on a large repository) |
| `fetch` | no-op: refs live on the server and every history read queries it |
| `update` | `svn update`; a commit from an out-of-date working copy fails, so run it before editing (Git: `pull --ff-only`, hg: `pull -u`, fossil: `update`) |
| `checkout <url> <dest>` | `svn checkout` (Git and hg: `clone`; not supported on fossil). There is no working copy to detect yet, so it needs `--backend` |
| `push` | error: `commit` already published the change |

A caller using the Python API tells the models apart with
`VCSBackend.distributed`; a skill using the CLI checks for
`magpie-vcs detect` printing `svn`.

Supported scope, and what is not:

- **Layout.** Only the conventional `trunk` / `branches/<name>` /
  `tags/<name>` layout, read from the working copy's URL with the
  *rightmost* marker winning (`^/branches/projects/foo/trunk` is `foo`'s
  `trunk`). A checkout of a subdirectory that is itself named `trunk`,
  `branches` or `tags` is misread, and other repository organisations are
  not supported: there `branch` reports the repository-relative path and
  `new-branch` / name-based `switch` refuse (pass a URL or `^/` path to
  `switch`).
- **Branch names** are one path segment; nested names (`team/fix`) are
  refused by `new-branch` and by name-based `switch`. A branch or tag may
  be named `trunk` (`branches/trunk` is a branch, not the trunk).
- **Partial `new-branch`.** The server-side copy and the local switch are
  two steps. If the switch fails after the copy succeeded, the branch
  exists on the server and the working copy stays where it was; recover
  with `switch <name>`, not another `new-branch`.

### Jujutsu (jj)

The `jj` backend maps the operations onto Jujutsu's snapshot model and
bookmarks:

| Operation | JJ behaviour |
|---|---|
| `branch` | the local bookmark on `@` (the working-copy change), else on `@-`; empty when neither carries one |
| `new-branch <name>` | `jj bookmark create <name> -r @`: a bookmark on the working-copy change, which follows edits as Jujutsu snapshots `@` and lands on the commit `commit` records |
| `switch <ref>` | `jj new <ref>`: a new working-copy change on top of `<ref>` |
| `status` | `jj diff --summary` |
| `diff [--base] [--cached]` | `jj diff --git [--from <base>]`; `--cached` shows what `commit` records: the staged paths, or the whole working-copy change when nothing was staged |
| `stage <paths…>` | Jujutsu has no staging area, so the paths are remembered in `.jj/magpie-staged.json` for the next `commit` of the same change; an empty list is refused |
| `commit -m` | `jj commit -m <msg> -- <staged paths>` records the staged paths and leaves other changes in the new working-copy change; without staged paths it records all of `@`; when `@` carried no bookmark, the bookmark on `@-` advances to the new commit |
| `log` | `jj log --no-graph -r '::@- ~ root()'` (the committed history, excluding the working-copy change), one `<change-id> <subject>` line per commit; `--grep` / `--author` are regexes matched on the subject / author, `--since` takes an ISO 8601 date and compares the committer timestamp, and paths filter to commits touching them |
| `cat <rev> <path>` | `jj file show -r <rev> <path>` |
| `fetch [remote] [ref]` | `jj git fetch [--remote <remote>] [--branch <ref>]` |
| `push [-u] <remote> <ref>` | `jj git push --remote <remote> --bookmark <ref>`; `-u` is a no-op because Jujutsu tracks a pushed bookmark automatically |
| `update` | `jj git fetch`, then `jj rebase -d 'trunk()'` to move the working copy and its branch onto the updated trunk without merging |
| `checkout <url> <dest>` | `jj git clone <url> <dest>` |
| `reset-worktree` | `jj restore` (ignored files are preserved) |

A colocated Jujutsu/Git repository contains both `.jj` and `.git`; the
registry lists `jj` before `git`, so detection resolves it to `jj`.
Detection requires a Jujutsu release that provides `jj bookmark` and
`jj git push --bookmark` (tested with 0.48).

### Perforce (centralized model)

The `p4` backend maps the operations onto Perforce / Helix Core's
centralized changelist model.
[`tools/perforce/`](https://github.com/apache/magpie/blob/main/tools/perforce/README.md) carries the full binding and
changelist recipes; the short version:

| Operation | Perforce behaviour |
|---|---|
| Detect workspace | a `P4CONFIG` file (default `.p4config`, or `P4CONFIG` env naming another file) at or above the path; the config file's directory is the workspace root |
| `branch` | the workspace's stream (`clientStream` from `p4 -ztag info`), else its client name |
| `status` | `p4 -ztag opened` plus the reconcile preview in `p4 status`, one `M` / `A` / `D` `<path>` line per changed path |
| `diff [--base] [--cached]` | `p4 diff -du` over opened files; `--base REF` appends `@REF` (a change, date or label, or a `#rev` / `@rev` spec); opened files are the staged set, so `--cached` is the same |
| `log` | `p4 -ztag changes -s submitted`, one `<change> <first description line>` per submitted change; `--grep` / `--author` are regexes, `--since` takes an ISO 8601 date |
| `prepare-paths <paths…>` | `p4 edit` for tracked files, `p4 add` for untracked ones and `p4 delete` for missing ones, skipping files already opened |
| `stage <paths…>` | `p4 reconcile -e -a -d`: opens modified, new and missing files on the given paths |
| `checkpoint (-m \| -F)` | puts the opened files in one numbered pending changelist described by the message and runs `p4 shelve -c <change>`; re-shelves with `-r` if already shelved. Shelving does not submit or revert the files |
| `commit (-m \| -F)` | `p4 submit -d <msg>` for the default changelist, or updates the single numbered changelist's description and runs `p4 submit -c <change>`; both publish the change |
| `fetch` / `push` | `fetch` is a no-op; `push` refuses because `commit` already submitted |
| `update` | `p4 sync` |
| `checkout` | not supported: create the workspace with `p4 client`, then `p4 sync` |
| `new-branch` / `switch` | refused: branches are server-side streams; create and switch them with `p4 stream`, `p4 switch` and `p4 sync` |
| `reset-worktree` | `p4 revert` for the opened files, then `p4 clean` for unopened edits and untracked files |
| `cat <rev> <path>` | `p4 print -q <path>@<change>` for a numeric change, date or label (what `log` prints); prefix `#` / `@` or pass `head` / `have` for a file revision |

A workspace with no `P4CONFIG` file is not detected, and `magpie-vcs` never
runs `p4 login` (an expired ticket fails as a `p4` error; the operator logs in
in their own terminal). `blame` is not an abstract operation: run
`p4 annotate` directly. Both `checkpoint` and `commit` refuse when the opened
files span more than one changelist.

### Adding a backend

A VCS bridge implements a concrete `VCSBackend` subclass — `detect()`, the
read operations, the write operations — and registers it in `BACKENDS`;
nothing else changes: detection, dispatch, the CLI, and every skill that
calls `magpie-vcs` pick it up automatically.

## Subversion-hosted projects

`magpie-vcs -C <checkout> probe` prints one JSON object saying whether the project is hosted in Subversion, and where.
[`setup config` and `setup adopt`](https://github.com/apache/magpie/blob/main/plugins/magpie-setup/skills/setup/config.md#step-3--scaffold-and-fill) run it and propose its `proposal` for `project.md`.
It is read-only and offline: it reads working-copy metadata and never runs a command that reaches a server.

```json
{
  "kind": "svn-working-copy",
  "svn_hosted": true,
  "svn": {"url": "https://svn.apache.org/repos/asf/foo/trunk", "repository_root": "https://svn.apache.org/repos/asf",
          "project_url": "https://svn.apache.org/repos/asf/foo", "line_of_work": "trunk",
          "layout": "trunk/branches/tags", "uuid": "…", "source": "svn info"},
  "proposal": {"vcs_backend": "svn", "svn_url": "https://svn.apache.org/repos/asf/foo",
               "svn_repository_root": "https://svn.apache.org/repos/asf", "upstream_default_branch": "trunk"},
  "notes": []
}
```

It also carries `path`, `backend` and `root`, as `detect` and `root` would print them.

### What `probe` detects

| `kind` | Evidence | Repository root |
|---|---|---|
| `svn-working-copy` | a `.svn/` directory at or above the path; read with `svn info --xml`, or from `.svn/wc.db` when `svn` 1.9+ is missing or fails | yes |
| `git-svn-clone` | `svn-remote.<name>.url` in the git config; the line of work is that URL plus the `fetch` path | from `.git/svn/.metadata` once git-svn has fetched, else `null` |
| `git-svn-mirror` | no `svn-remote`, but HEAD's message carries a `git-svn-id: <url>@<rev> <uuid>` trailer, as on a mirror built with git-svn | `null`: not knowable offline |
| `git`, `hg`, `fossil`, `jj`, `p4` | anything else that backend detects | — |
| `none` | no working copy | — |

`layout` is `trunk/branches/tags` when the URL contains one of those markers (the rightmost wins, as in the [`svn` backend](#subversion-centralized-model)), and `other` otherwise.
For `other`, `svn_url` is the checkout's own URL, `upstream_default_branch` is `null`, and a note says the backend's `new-branch` and name-based `switch` refuse there.

Not detected:

- **A mirror with no git-svn trailer**, such as one built by another converter, or a GitHub repository whose description or README says it mirrors Subversion.
  Both need the network or a guess; `probe` reports plain `git`, and the user says otherwise.
- **A project that moved from Subversion to Git.** Its old commits carry `git-svn-id`, but HEAD does not, so it is reported as `git`, which is right.
- **Local git-svn commits** are not a problem: the `svn-remote` config is read before HEAD.

A Git checkout inside an svn working copy is reported as `git`, with a note naming the working copy.

### What setup writes

On a Subversion-hosted project, setup proposes these `project.md` keys, and writes them only when the user confirms:

| Key | Value |
|---|---|
| `vcs_backend` | `svn` |
| `svn_url` | the project base URL, above `trunk` / `branches` / `tags` |
| `svn_repository_root` | the repository root, when `probe` knows it |
| `upstream_default_branch` | `trunk`, for the conventional layout only |

A `git-svn-clone` or `git-svn-mirror` checkout is Git: `magpie-vcs` drives it with the `git` backend, which cannot commit to Subversion.
With `vcs_backend: svn`, a skill passing `--backend svn` then fails on it until the user makes an `svn checkout` of the project; setup says so, and never runs the checkout itself.
A Git project's values are unchanged.

### Skills that assume GitHub

`upstream_repo` and `upstream_default_branch` are GitHub-shaped.
On a project with `vcs_backend: svn`:

- **Forge skills** read `upstream_repo` as a GitHub slug for pull requests, issues, Actions or the API: the `pr-management` family, `contributor-growth`, `reviewer-routing`, `pre-first-pr-check`, `ci-runner-audit` and `workflow-security-audit`.
  They apply only when the project really has a GitHub repository; with `upstream_repo` left `TODO`, they name the missing value when they need it instead of guessing one.
- **Dev-loop skills** run `git` inline in the upstream checkout: `security-issue-fix`, `issue-fix-workflow`, `issue-reproducer`, `issue-reassess`, `pairing-self-review`, `pairing-multi-agent-review`, `pr-management-code-review` and `pr-management-stack-review`.
  They work against an SVN working copy only once they call `magpie-vcs`; until then they need a Git checkout.
- **Skills that resolve `<default-branch>`** get `trunk`: the `issue` triage, stale-sweep, backlog and reassess-stats skills, `audit-finding-fix`, `flaky-test-triage`, the dependency and licence audits, `security-issue-invalidate`, `security-model-verify` and `release-prepare`.
  `trunk` is right wherever they only name the line of work; where they build a GitHub URL or a Git ref from it, they need the GitHub repository or Git checkout above.
- **On a project with `vcs_backend: p4`**, `branch` reports the stream or client name, `new-branch` and `switch` refuse, and a change goes public at `commit`.

## Publication gate

Three operations serve the [`security-issue-fix`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-fix/SKILL.md) skill,
which must not let a change reach a public surface before the security team clears it:

- **`fix-flow [--declared VALUE]`** prints, as JSON, the backend, whether it is distributed,
  and the flow: `pull-request` (distributed; the change becomes public at `push`)
  or `patch-then-commit` (`svn`; public at `new-branch` and `commit`, or `p4`; public at `commit`).
  `--declared` takes the manifest's *Tools enabled → Source control* value
  (`github`, `git`, `asf-svn`, `svn`, `subversion`, `hg`, `fossil`, `jj`,
  `jujutsu`, `p4`, `perforce`);
  a working copy that contradicts it exits `2`, and with no working copy the declared value decides.
- **`scrub`** checks a commit message (`-F`), the lines the working-copy diff adds (`--diff`) or a patch adds (`--diff-file`),
  and a branch name (`--branch`) for embargoed wording:
  a CVE id, `CVE`, `vulnerability`, `security fix`, `advisory`, `security@`, the CVE-tool URL, `exploit`,
  and vulnerability-class names (`XSS`, `SSRF`, `path traversal`, …) —
  the machine-checkable subset of the skill's
  [forbidden-term list](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-fix/implementation-plan.md#5c-commit-message-and-pr-title).
  `--term` adds a term (a reporter's name), `--private-file` names private text (the tracker issue, saved to a file)
  that the message must not quote eight or more words of,
  and `--allow <label>` drops a default term — the user's explicit call, never the skill's.
  Only added lines are checked: removed and context lines are already public.
  Exit `0` clean, `1` with hits; the JSON lists each hit's surface, term, file and line.
- **`propose-commit -F <msg> --expect <path>…`** (centralized backends only) is the commit proposal the skill shows.
  Because `svn commit` takes every change in the working copy, it lists what would be committed,
  blocks on a changed path outside the agreed `--expect` list or on a conflict,
  scrubs the message, the diff, the new files about to be staged, and `--branch`,
  and only when nothing blocks prints the exact `magpie-vcs` commands
  (`new-branch --scrub`, `stage`, `commit --scrub -F`), without the `uv run --project …` prefix.
  Exit `0` ready, `1` blocked.

`--scrub` on `commit` and `new-branch` runs the same scrub again at execution time
(the message and the change being committed; the branch name, which also lands in the copy's log message)
and exits `3` before the VCS runs when it finds a hit.
It is opt-in because the tool is generic: other skills commit ordinary changes whose messages may say "advisory".
The security fix flow always passes it.

## How to use

```bash
# run the tests
uv run --project tools/vcs --group dev pytest

# in a skill / shell, against an upstream checkout
uv run --project tools/vcs magpie-vcs -C ~/code/foo detect
uv run --project tools/vcs magpie-vcs -C ~/code/foo status
uv run --project tools/vcs magpie-vcs -C ~/code/foo probe
```

Exit codes: `0` success, `1` for `clean` when the tree is dirty and for
`scrub` / `propose-commit` when something blocks, `2` for any `VCSError`
(unknown/unsupported backend, failed command), `3` when `--scrub` refuses
a `commit` or `new-branch`.
