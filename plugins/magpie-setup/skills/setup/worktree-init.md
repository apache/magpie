<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/legal/release-policy.html -->

# worktree-init — share the main checkout's snapshot from a worktree

> **On the recommended path, a worktree needs nothing.** A marketplace
> install keeps its plugin state in one user-scope store, and everything
> `adopt` writes — the floor lock, the derived wiring, the project's
> configuration — is **committed**, so git checks it out into every
> worktree by itself.
>
> This sub-action exists for what is **gitignored**, and therefore exists
> per working directory rather than arriving with the checkout:
>
> | You have | A worktree needs |
> |---|---|
> | Marketplace install, repo adopted | nothing from the framework — the plugins are user-scope and everything `adopt` commits is checked out by git |
> | Marketplace install, configured with [`config`](config.md) | nothing — the personal layer is found from the worktree by itself (Step 0b) |
> | Pinned snapshot install, adopted or not | the snapshot link *and* the per-worktree skill symlinks — Steps 1 and 1b. Both are gitignored, so git brings neither |
> | Self-adoption in the framework checkout | neither of those: here `skills/` and its relays are committed, so the checkout already has them |
> | **Any of the above, under the secure sandbox** | this worktree's absolute path in its own gitignored `.claude/settings.local.json` — Step 1c |
>
> Two consequences worth stating plainly. **Adoption needs nothing here:**
> the floor lock, the derived wiring and the project's configuration are
> all committed, so a worktree of an adopted repo has them already. And
> the last row applies whatever you installed — which is why running this
> in a new worktree is worth it even when the first four rows say no.
>
> Run it when unsure: it reports what it found and changes nothing it
> does not have to.

`adopt` and `update` are **main-checkout-only**. A new git
worktree of an already-adopted tracker repo gets the framework
state by **symlinking** its `.apache-magpie/` directory to the
main checkout's snapshot, rather than maintaining its own copy.
One snapshot on disk, one upgrade source, every worktree always
current.

This sub-action is the worktree counterpart of `adopt`:

- **`adopt`** runs in the main checkout, fetches the snapshot,
  writes both lock files, and wires up symlinks.
- **`worktree-init`** runs in a worktree, validates the main is
  adopted, and points the worktree's `<snapshot-dir>` at the
  main's. Nothing is fetched; no lock files are written.

The skill is idempotent: re-running on a worktree that already
has the right symlink is a no-op.

## Step 0 — Pre-flight

1. **Confirm we are in a git worktree, not the main checkout.**
   Compare `git rev-parse --git-dir` against
   `git rev-parse --git-common-dir`. They are equal in the main
   checkout and different in a worktree. If equal, stop:

   > *"You appear to be in the main checkout (`<path>`).
   > `worktree-init` only runs in a worktree. Use
   > `setup` (or `setup update`) here
   > instead."*

2. **Resolve the main checkout's path.** Take
   `$(cd "$(git rev-parse --git-common-dir)" && pwd)`; the
   parent of that is the main checkout's working tree. Pin
   the result as `<main>` for the rest of this flow.

3. **Confirm the main checkout is adopted.** Check that
   `<main>/.apache-magpie/` exists and that
   `<main>/.apache-magpie.lock` exists. If either is missing,
   stop:

   > *"The main checkout at `<main>` is not adopted yet. From
   > the main checkout: `cd <main> && setup`. Re-run
   > `worktree-init` here once that is complete."*

4. **Inspect the worktree's `<snapshot-dir>` state.** Four
   possibilities, each handled below:

   | Current state | Action |
   |---|---|
   | Missing | Step 1 — create the symlink. |
   | Symlink to `<main>/.apache-magpie/` | No-op. Surface "already wired" and stop. |
   | Symlink to **something else** | Step 1 with a move-aside warning. The skill backs the existing link up, names what it pointed at, and asks the user to confirm before replacing. |
   | Regular directory (per-worktree snapshot from before this convention) | Step 1 with a move-aside warning. Back up the directory to `.apache-magpie.bak.<timestamp>` and create the symlink. **Do not** `rm -rf` without confirmation — the directory may hold uncommitted local edits the operator wants to preserve before the framework standardised on snapshot-from-main. |

## Step 0a — Is there anything to do at all?

Before either link, work out whether this worktree needs one:

- **No `.apache-magpie/` in the main checkout** → no snapshot to share;
  this is a marketplace install. Skip Step 1.
Personal configuration never needs a link (Step 0b), so the snapshot is
the only thing this step can find to share.

If there is no snapshot there is nothing to link — say so:
*"nothing to link: the plugins are user-scope and the project's
configuration is committed."* That is the expected outcome on the
recommended path, and reporting it as a finished state is the point. Do
not treat it as a failed run, and do not go looking for something to
create.

**Then carry on to Step 1c anyway.** The sandbox allowlist is
per-worktree whatever the install method is, and it is the one thing a
marketplace-installed, fully adopted repo still needs here. Skipping to
the end because the links were unnecessary is how a worktree ends up
unable to read its own files.

## Step 0b — Personal configuration needs no link

A worktree finds the personal configuration on its own, so this step
creates nothing:

- **Not adopted** → the personal layer is `<git-common-dir>/apache-magpie/`,
  inside the git directory every worktree of the clone shares.
- **Adopted** → `.apache-magpie-local/` is gitignored, so a fresh
  worktree has none, and every skill falls back to the main checkout's,
  file by file; `config` run from the worktree writes there too. A file
  the worktree keeps in its own `.apache-magpie-local/` wins over the
  main checkout's, which is how one worktree holds a value of its own.

Report which of the two applies, in one line.
A worktree that still carries a `.apache-magpie-local` **symlink** from an
earlier version of this step keeps working; say it is no longer needed
and offer to remove it, never remove it unasked.

## Step 1 — Create the snapshot symlink

```bash
ln -s <main>/.apache-magpie <worktree>/.apache-magpie
```

**Trusted external skill sources.** If the main checkout has a
`.apache-magpie-sources/` directory (the adopter trusts at least
one [external source](https://magpie.apache.org/docs/skill-sources/)), share
it the same way so this worktree's source-skill symlinks resolve
against one snapshot on disk:

```bash
# only when <main>/.apache-magpie-sources exists:
ln -s <main>/.apache-magpie-sources <worktree>/.apache-magpie-sources
```

Then verify the chain end-to-end:

- `ls -la <worktree>/.apache-magpie` returns a symlink pointing
  at `<main>/.apache-magpie`.
- `ls <worktree>/.apache-magpie/skills/` lists the
  same skills as `ls <main>/.apache-magpie/skills/`.
- when sources are in use, `ls -la <worktree>/.apache-magpie-sources`
  is likewise a symlink to `<main>/.apache-magpie-sources`.

## Step 1b — Wire up the worktree's per-target symlinks

The snapshot symlink in Step 1 only makes the framework's
*source* available to this worktree. The per-skill symlinks (the
gitignored entries the agent harness actually resolves) live in
**every active target dir** ([`agents.md`](agents.md) —
`.agents/skills/` (universal), `.claude/skills/`,
`.github/skills/`, plus any present holdout) and are
**per-worktree** — each working copy needs its own in every
target. A worktree branched from before adoption
landed, or branched from a state where the symlinks were
cleaned, has none on disk.

Compose the **effective family set** for this worktree:

- **Opt-in families** the project recorded — read from
  `<main>/.apache-magpie.lock` (the committed lock; the
  worktree shares it via git).
- **Always-on families** — every `family: setup` skill in the
  snapshot *except* `setup` itself, and every
  `family: utilities` skill, per
  [`SKILL.md` Golden rule 8](SKILL.md#golden-rules) (read the
  `family:` frontmatter key, not the name prefix). These
  are added unconditionally, never read from the lock.

Wiring follows the **canonical-plus-relay** model
([`agents.md`](agents.md)), with no per-layout variation. For each
framework skill in the effective family set:

- **Canonical (`.agents/skills/`)** — ensure
  `<worktree>/.agents/skills/magpie-<skill>` →
  `../../.apache-magpie/skills/<skill>/` (the worktree's snapshot
  symlink from Step 1). Create if missing, repair if broken or
  pointing at the wrong path, leave alone if correct.
- **Relays (`.claude/skills/`, `.github/skills/`, any present
  holdout)** — ensure `<worktree>/<target>/skills/magpie-<skill>`
  → `../../.agents/skills/magpie-<skill>`. Create / repair / leave
  alone the same way.

All these entries are gitignored and per-worktree.

The worktree's target directories themselves — `.agents/skills/`,
`.claude/skills/`, `.github/skills/`, any holdout — are **not**
framework artefacts; they are checked into the repo as part of the
adopter's layout, so every worktree inherits them via the
ordinary `git worktree add` flow. `worktree-init` only wires the
`magpie-*` entries inside them; it does not touch the
directories.

Pick a framework skill symlink that should now exist in **each**
active target dir (e.g.
`<worktree>/.agents/skills/magpie-security-issue-sync/SKILL.md`
and `<worktree>/.claude/skills/magpie-security-issue-sync/SKILL.md`)
and confirm `readlink -f` resolves each into
`<main>/.apache-magpie/...` rather than dangling — same
sanity check as Step 1's bottom bullet, just now end-to-end
from agent-harness path through the worktree's symlink
through the snapshot symlink to the framework source, in every
target.

## Step 1c — Add the worktree to its own project-local sandbox allowlists

Defensive against
[issue #197](https://github.com/apache/magpie/issues/197) —
`sandbox.filesystem.allowRead: ["."]` does not in practice cover
the worktree's working dir, so reads under this worktree fail
under the sandbox until an explicit absolute path is added. See
[`setup-isolated-setup-install/SKILL.md` → Step P](../isolated-setup-install/SKILL.md#step-p--project-root-coverage-in-the-sandbox-allowlists)
for the underlying rationale.

If `~/.claude/scripts/sandbox-add-project-root.sh` is installed,
invoke it from the worktree's working directory (no
`--all-worktrees` flag — only this one worktree needs adding;
the helper picks up the current worktree's
`git rev-parse --show-toplevel` and writes the abs path to
`<this-worktree>/.claude/settings.local.json`):

```bash
"$HOME/.claude/scripts/sandbox-add-project-root.sh"
```

**Invoke with `dangerouslyDisableSandbox: true`** — the target
`settings.local.json` is in Claude Code's built-in sandbox
`denyWithinAllow` set, so a sandboxed Bash write fails with
`operation not permitted`. Surface the bypass proposal to the
operator *before* invoking; name the helper and the target file
(`<worktree>/.claude/settings.local.json`); confirm. Reason:
*"writing project-local sandbox-allowlist entry (issue #197
fix)"*.

The helper writes to **project-local** scope, not user-scope —
each worktree carries its own `.claude/settings.local.json`
entry, and the per-worktree file is gitignored. The helper is
idempotent (no-op when already added) and exits 0 when
prereqs are missing (no `jq`, not in a git repo). Surface a
one-line recap row for the Step 2 summary:

- ✓ already covered, OR
- + added `<worktree-path>`, OR
- ⚠ helper not installed — `setup-isolated-setup-install` to wire it up.

`worktree-init` does **not** fail when the helper is absent;
secure-agent isolation is independent of framework adoption.

## Step 1d — agent-guard needs nothing here

Nothing to do. This step is retained only to say so, because
earlier versions of the framework seeded a per-worktree copy of
the guard here and operators may still expect it.

The deterministic guard
([`tools/agent-guard`](../../../../tools/agent-guard/README.md)) runs
from wherever it is installed **once**, never from a per-worktree
copy:

- **Plugin install** (`magpie-agent-guard`) — the plugin's
  `hooks/hooks.json` registers the `PreToolUse` hook and resolves the engine
  with `${GROK_PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}`.
  Nothing is repository-local, so a worktree is covered the moment it exists.
- **Snapshot install** — the hook loads the [staged guard engine](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md)
  for the snapshot's version from `~/.local/share/apache-magpie/<harness>/agent-guard/<version>/`,
  and Step 1 above already points this worktree's `.apache-magpie/`
  at the main checkout's, so the worktree reads the same version and
  loads the same staged copy. Nothing is staged per worktree.
- **User-scope secure setup** — `~/.claude/scripts/agent-guard.py`,
  wired from `~/.claude/settings.json`, is repository-independent
  by construction.

Skill-owned guards need no seeding either: the engine scans every
`skills/<skill>/guards` in the framework tree it runs from, so they
are live wherever the framework is.

Surface one recap row for Step 2: `✓ agent-guard runs from the
install, nothing seeded per worktree`.

## Step 1e — The worktree's own local agent settings

`.claude/settings.local.json` is per worktree, and the committed
`.claude/settings.json` holds only the shared floor; without the local file
`gh` loses its sandbox exclusion and every read-only allow prompts. Run
[`setup update` → Reconcile the local agent settings](update.md#reconcile-the-local-agent-settings)
for this worktree, including the
[ASF network fragment selection](update.md#asf-network-fragment-selection).
Resolve `project.md` with the existing personal-first precedence and
main-checkout fallback, but select and propose the fragment for **this
worktree's** `.claude/settings.local.json` only when ASF is explicitly
declared. A non-ASF worktree must not receive those grants.

Do not copy the main checkout's `.claude/settings.local.json`: it holds
that checkout's own absolute paths (Step 1c writes this worktree's), and
copying them would let this worktree's sandbox write to the main checkout.
Preserve existing worktree-local settings, stage the proposal and hand
the user the copy command. Do not silently apply network permissions.

## Step 2 — Recap

Print a short summary:

- The snapshot symlink that was just created or confirmed.
- The main checkout's resolved path.
- The framework version the main is pinned at (read from
  `<main>/.apache-magpie.lock`).
- The effective family set wired in Step 1b across every
  active target dir (`.agents/skills/`, the `.claude/`/`.github/`
  pair, any present holdout), split into *opt-in* and
  *always-on*, with per-skill ✓ / + / ↻ counts.
- The sandbox-allowlist recap row from Step 1c.
- The local-settings recap row from Step 1e: staged with the copy
  command given, or nothing to add.
- The agent-guard recap row from Step 1d (always ✓ — the guard
  runs from the install, not from a per-worktree copy).
- A reminder: `update` from the main, not from the worktree.

## Inputs

| Flag | Effect |
|---|---|
| `--force` | Replace an existing `<snapshot-dir>` (symlink or regular dir) without the confirmation prompt. Skips the move-aside backup. Use only when you are sure the existing state holds nothing worth keeping. |
| `dry-run` | Show what the skill would do without writing anything. |

## Adopter overrides

This sub-action does **not** touch `.apache-magpie-overrides/`.
That directory is committed in the tracker repo and is
worktree-local by design — different branches may carry
different overrides. Symlinking it would conflate branches.

## What this sub-action is NOT for

- **Fetching the framework.** Use `adopt` in the main checkout
  first.
- **Upgrading the framework version.** Use `update` in the
  main checkout; the symlink means every worktree sees the
  refreshed snapshot immediately.
- **Auto-running on `git worktree add`.** Adopters who want
  automatic worktree initialisation can wrap `git worktree add`
  with a script that calls `setup worktree-init` —
  the framework does not install that wrapper.

## Failure modes

| Symptom | Likely cause | Fix |
|---|---|---|
| Step 0 step 3 stops with "main checkout not adopted" | The main has never run `adopt`. | `cd <main> && setup`, then re-run `worktree-init` here. |
| `worktree-init` runs but skills still fail to resolve | The per-target `magpie-<skill>` symlinks (in `.agents/skills/`, the `.claude/`/`.github/` pair, or a holdout) are missing from this worktree's commit (the worktree was branched from before `adopt` ran on main). | Re-run `worktree-init` from main's `adopt` flow afterwards, or `git merge` / `git rebase` the branch carrying the symlink commits. |
| `<snapshot-dir>` is a regular directory and `--force` is not passed | A previous worktree snapshot is still on disk. | Re-run the skill, accept the move-aside prompt, then optionally inspect `.apache-magpie.bak.<timestamp>` for any non-snapshot content before deleting. |
