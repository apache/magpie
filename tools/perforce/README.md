<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Perforce / Helix Core](#perforce--helix-core)
  - [Prerequisites](#prerequisites)
  - [Configuration](#configuration)
  - [Centralized-model divergences](#centralized-model-divergences)
  - [Operations](#operations)
  - [How to use](#how-to-use)
  - [Scope and limitations](#scope-and-limitations)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Perforce / Helix Core

**Capability:** contract:source-control

**Kind:** implementation

**Vendor:** Perforce

Perforce / Helix Core (`p4`) binding of the abstract source-control
capability defined in
[`tools/github/source-control.md`](../github/source-control.md). The
runnable backend is `PerforceBackend` in
[`tools/vcs/`](../vcs/README.md) (backend name `p4`); this directory
documents the centralized workflow and the `p4` command recipes it maps
onto. Helix Swarm review integration is not included.

## Prerequisites

- **Runtime:** Python 3.14 run via `uv` through
  [`tools/vcs`](../vcs/README.md); stdlib-only, no separate package.
- **CLIs:** `p4`, a Helix Core client release that provides `-ztag`,
  `status`, `reconcile` and `--field`.
- **Credentials / auth:** the operator's cached Perforce ticket or a
  configured `P4USER` / `P4PORT` / `P4CLIENT` pair. The tool inherits
  whatever auth the `p4` binary uses and never runs `p4 login`.
- **Network:** the Perforce server named by `P4PORT` for server-backed
  reads and writes (`changes`, `print`, `reconcile`, `status`, `shelve`,
  `submit`, `sync`). Workspace detection reads `P4CONFIG` locally and is
  offline.
- **Optional:** none.

## Configuration

`magpie-vcs` detects a Perforce workspace by its `P4CONFIG` file, the
configuration file named by `P4CONFIG` (default `.p4config`) that
Perforce itself searches for upward from the working directory. Put the
workspace's `P4PORT`, `P4USER` and `P4CLIENT` in that file. A workspace
without a `P4CONFIG` file is not detected; force the backend with
`--backend p4` or `MAGPIE_VCS=p4` if needed.

Declare `vcs_backend: p4` in `<project-config>/project.md`. Skills pass
it as `--backend p4`, and `fix-flow --declared` accepts both `p4` and
`perforce`.

## Centralized-model divergences

The abstract capability contract was designed against a distributed
model (Git). Perforce is centralized, and its unit of pending work is a
changelist, not a branch:

| Distributed assumption | Perforce reality |
|---|---|
| Local commits exist before push | Open files live in the default changelist or a numbered pending changelist; `p4 submit` lands them on the server. `commit` is the publication point. |
| Cheap local branches via refs | Branches are server-side streams or client views. `magpie-vcs` neither creates nor switches streams; use `p4 stream`, `p4 switch` and `p4 sync` directly. |
| A staging area indexes changes | Files must be opened before they are submitted: `p4 edit` for a tracked edit, `p4 add` for a new file, `p4 delete` for a removal. Opened files are the submitted set. |
| Working copy is a full clone | A workspace is a client view mapping depot paths to local paths; a file outside the view is not managed. |
| `fetch` then `push` | `p4 sync` updates the workspace and `p4 submit` publishes; there is no fetch/push split. `fetch` is a no-op and `push` refuses. |
| `git stash` parks work | `p4 shelve -c <change>` stores a non-landed copy of a numbered pending changelist on the server; `checkpoint` does this for the current opened set. |
| Tags are lightweight refs | Labels and streams carry release/branch structure; neither is managed by `magpie-vcs`. |

## Operations

| Abstract operation | `magpie-vcs` binding | `p4` command |
|---|---|---|
| Locate the workspace | `root`, `detect` | `P4CONFIG` file walked upward |
| Current line of work | `branch` | the workspace's stream (`clientStream` from `p4 -ztag info`), else its client name |
| Inspect state | `status`, `clean` | `p4 -ztag opened` plus the reconcile preview in `p4 status`; prints `M` / `A` / `D` per path |
| Show changes | `diff [--base REF] [--cached] [paths…]` | `p4 diff -du` over opened files; `--base` adds `@REF`; opened files are the staged set |
| History read | `log [-n N] [--grep RE] [--author RE] [--since ISO] [paths…]` | `p4 -ztag changes -s submitted`; prints `<change> <first description line>` |
| Prepare paths before editing | `prepare-paths <paths…>` | `p4 edit`, `p4 add` or `p4 delete` per path, skipping files already opened |
| Stage real changes | `stage <paths…>` | `p4 reconcile -e -a -d`: modified files open for edit, new ones for add, missing ones for delete |
| Record the change | `commit (-m MSG \| -F FILE)` | `p4 submit -d MSG` for the default changelist, or update the description of the single numbered changelist and `p4 submit -c N` |
| Save without landing | `checkpoint (-m MSG \| -F FILE)` | create (or update) one numbered pending changelist holding the opened files and `p4 shelve -c N`; `shelve -r -c N` refreshes an existing shelf |
| Sync workspace | `update` | `p4 sync` |
| First checkout | `checkout` (not supported) | create the workspace with `p4 client` and run `p4 sync` |
| Publish | `push` (refused) | `commit` already ran `p4 submit` |
| Reset workspace | `reset-worktree` | `p4 revert` every opened file, then `p4 clean` for unopened edits and untracked files |
| File at revision | `cat <rev> <path>` | `p4 print -q path@<change>` for a change number, date or label (what `log` prints); prefix the revision with `#` or pass `head` / `have` for a file revision |
| Blame | not an abstract operation | `p4 annotate -q -c <path>` directly |

## How to use

Perforce requires a tracked file to be opened before it is modified, and
a numbered pending changelist is the unit a reviewer can inspect or
unshelve. The usual flow is:

```bash
# Open tracked files before editing them (or let `stage` reconcile afterwards)
uv run --project tools/vcs magpie-vcs -C <workspace> prepare-paths <paths…>>

# Inspect the opened set and its unified diff
uv run --project tools/vcs magpie-vcs -C <workspace> status
uv run --project tools/vcs magpie-vcs -C <workspace> diff

# Save work for review without contributing it to the depot
uv run --project tools/vcs magpie-vcs -C <workspace> checkpoint -F /path/to/message.txt
p4 describe -S <change>                       # shelved files and their diffs
p4 unshelve -s <change> -c <reviewer-change>  # apply the shelf elsewhere

# Land the change once confirmed: submits with the message
uv run --project tools/vcs magpie-vcs -C <workspace> commit -F /path/to/message.txt

# Read the landed change, its history and its annotations
p4 describe -s <change>
p4 changes -s submitted <path>
p4 annotate -q -c <path>
```

`checkpoint` moves the files opened in the default changelist into a new
numbered pending changelist described by the message, or updates and
re-shelves the single numbered changelist the opened files already
belong to. Shelved files remain open in the changelist; a later `commit`
updates that changelist's description and submits it. Both `commit` and
`checkpoint` refuse when the opened files span more than one changelist.

`stage` uses `p4 reconcile` on the exact paths given: unchanged tracked
files are not opened, modifications outside the given paths are not
picked up, and `P4IGNORE` applies as the workspace configures it. Use
`prepare-paths` for the conventional edit-before-write flow; use `stage`
when a patch or external tool changed files first.

## Scope and limitations

- **Streams and branches** are managed in Perforce, not here:
  `create-branch` and `switch` refuse with the command to use instead.
- **Helix Swarm** reviews are the change-request analogue for pull
  requests, but are out of scope for this bridge.
- **Checkout** is not supported: a Perforce workspace is created with
  `p4 client`, then `p4 sync`.
- **One pending changelist at a time** is assumed for `checkpoint` and
  `commit`; a workspace whose opened files span several changelists is
  refused until they are consolidated with `p4 reopen`.
- **Auth stops, never prompts**: an expired ticket or missing login
  fails as a `p4` error; the operator runs `p4 login` in their own
  terminal.
