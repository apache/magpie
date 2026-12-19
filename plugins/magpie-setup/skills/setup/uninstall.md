<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/legal/release-policy.html -->

# uninstall — remove the apache-magpie framework from an adopter repo

The reverse of [`install.md`](install.md). Removes the framework
artefacts the install flow installed — gitignored snapshot,
gitignored local lock, framework-skill
symlinks **in every active target dir** ([`agents.md`](agents.md)
— `.agents/skills/`, `.claude/skills/`, `.github/skills/`, plus
any present holdout), the matching `.gitignore` blocks,
post-checkout hook, the agent-guard `hooks.PreToolUse` wiring in
`settings.local.json` (plus any leftover
`.claude/hooks/agent-guard.py` + `guards.d/` from a framework
version that still copied the engine), the Magpie-owned
Codex project policy (`.codex/config.toml` values +
`.codex/rules/magpie.rules`), the adoption
sections in `README.md` / `AGENTS.md` / `CONTRIBUTING.md`, and the
committed `setup` skill itself. **The committed lock,
`.apache-magpie.lock`, is not on this list** — see
[Committed default set](#committed-default-set) below for why.

> **Critical — tear down *all* target dirs.** Removing only the
> `.claude/skills/` + `.github/skills/` pair would **orphan** the
> `.agents/skills/magpie-*` links (and any holdout's) — dangling
> symlinks into a snapshot that no longer exists, plus stale
> `.gitignore` blocks. The removal must cover every active target
> dir per [`agents.md`](agents.md).

By default the adopter-authored `.apache-magpie-overrides/`
directory is **preserved** — it contains hand-written
customisation that is not the framework's to delete. Pass
`--purge-overrides` to remove it too.

This sub-action is destructive on disk and on the index. It
always surfaces the full removal plan first and requires one
explicit confirmation before any write.

> **Scope: the pinned snapshot install only.** A **marketplace**
> install — the default path — put nothing in the repo, so there
> is nothing here to reverse: it is removed with the client's own
> verb (`/plugin uninstall <plugin>@apache-magpie` in Claude
> Code, `codex plugin remove <plugin>@apache-magpie`,
> `agy plugin uninstall magpie`,
> `pi remove git:github.com/apache/magpie`, removing
> `~/.agents/plugins/magpie/` for Goose). If the repo has no
> `.apache-magpie.lock` and Magpie is plugin-installed, print
> that command instead of a snapshot removal plan.
> If Antigravity secure setup was installed, first follow the
> [Antigravity cleanup contract](https://magpie.apache.org/docs/adapters/harnesses/antigravity/#setup-isolated-lifecycle)
> to propose removing the user-scope guard registration before uninstalling the plugin.
> On Pi, `pi remove` takes the guard, rules and sandbox with the skills, so
> nothing else needs cleaning up — say so, since the user loses the secure
> setup with it.
> On Goose, removing the plugin directory takes the guard hook and the
> sandbox runtime with it, and `agent-iso goose` then refuses to start —
> say so too.
> Then stop. When **both**
> installs are live, this sub-action removes only the repo-side
> one — say so explicitly, so the user is not surprised that the
> skills are still there afterwards.

## When to use

- The project decided to stop using apache-magpie.
- The repo was adopted experimentally and the experiment is
  over.
- The adoption was scoped to a fork / branch and that branch
  is being cleaned up before merge.

If the goal is to **change install method or version**, use
[`setup update`](update.md) instead — that path
preserves overrides and re-uses the existing wiring.

If the goal is to **move from the snapshot install to the
marketplace install** (the common direction — the project no
longer needs a committed pin), this is the right sub-action: run
it, then install the plugins per
[`install.md` → Step M0b](install.md#step-m0b--pre-fill-from-the-committed-floor).
Doing it in that order avoids the double-install trap in
[`SKILL.md` Golden rule 10](SKILL.md#golden-rules).

If the goal is to **temporarily detach for debugging** (e.g.
test what a skill looks like without overrides), edit the
relevant override file rather than uninstalling.

## Inputs

- `--purge-overrides` — also `git rm -r` the
  `.apache-magpie-overrides/` directory. Default: preserve.
  Surfaces uncommitted edits on any override file before
  removal — the user confirms once more if any are present.
- `dry-run` — print the removal plan and stop. No writes, no
  confirmation prompt.

## Step 0 — Pre-flight

1. Confirm we are in a git repo (`git rev-parse
   --show-toplevel`).
2. **Confirm we are in the main checkout, not a git worktree.**

   <!-- BEGIN MAGPIE BLOCK: main-checkout-precheck — generated from tools/dev/blocks/main-checkout-precheck.md -->

   Compare `git rev-parse --git-dir` against
   `git rev-parse --git-common-dir` — they are equal in the
   main checkout and different in a worktree.

   <!-- END MAGPIE BLOCK: main-checkout-precheck -->

   If different, stop with:

   > *"`uninstall` runs in the main checkout, not a worktree.
   > Uninstalling removes the shared snapshot every worktree
   > points at; running from a worktree would leave the main
   > and other worktrees in a half-removed state. From the
   > main: `cd <main-path> && setup uninstall`. To
   > undo just this worktree's symlink without touching the
   > main, `rm <worktree>/.apache-magpie` manually."*
3. Confirm we are **not** in `apache/magpie` itself
   (`git remote get-url origin`); refuse if it resolves to the
   framework — the framework is not "adopted into" itself.
4. Confirm `<committed-lock>` (`.apache-magpie.lock`) is
   present. If missing, the repo is not adopted — surface and
   stop. (If only the snapshot is present without a committed
   lock, the adopter ran the install recipe but never
   completed `setup install`; treat that as not-yet-
   adopted and stop with the same message.)
5. Compute the **active target set** per
   [`agents.md`](agents.md): the canonical `.agents/skills/`, the
   `.claude/skills/` + `.github/skills/` relay pair, and any
   holdout dir present. There is no skills-dir convention to
   detect — every target carries `magpie-*` symlinks in the same
   canonical-plus-relay shape.

## Step 1 — Inventory what was installed

Build a concrete list of every artefact the uninstall flow
would touch. The inventory drives the plan in Step 2 and
distinguishes *present* from *absent* (skip absent items
silently — adopt is configurable, so not every adopter has
every artefact).

| Artefact | Path | Inspect |
|---|---|---|
| Snapshot | `<snapshot-dir>/` | exists + non-empty |
| Local lock | `<local-lock>` | exists |
| `.gitignore` entries | `<repo-root>/.gitignore` | which of the entries from [`install.md` Step 7](install.md) are present |
| Framework-skill symlinks | **Every active target dir** ([`agents.md`](agents.md)): the canonical `.agents/skills/` (always present), the `.claude/skills/` + `.github/skills/` relay pair, and any present holdout (`.windsurf/skills/`, `.goose/skills/`) | each `magpie-*` symlink — canonical entries resolving into `<snapshot-dir>/skills/`, relays resolving into `.agents/skills/magpie-*` — in **each** target dir |
| Post-checkout hook | `<repo-root>/.git/hooks/post-checkout` | exists + invokes `~/.claude/scripts/sandbox-add-project-root.sh` (older hooks additionally seeded `.claude/hooks/agent-guard.py`) |
| agent-guard wiring | the `hooks.PreToolUse` entry in `<repo-root>/.claude/settings.local.json`, plus any leftover `<repo-root>/.claude/hooks/agent-guard.py` + `guards.d/` | exist (gitignored, per-machine). Unlike the committed `settings.json`, `settings.local.json` is agent-writable, so remove the entry directly rather than surfacing it for manual removal. The `magpie-agent-guard` **plugin**, if installed, is outside this repo — uninstalling the framework from a repo does not touch it; say so rather than silently leaving the guard active. |
| Antigravity guard | `~/.gemini/config/hooks.json` (user scope, not in the repo) | when its `magpie-agent-guard` entry points into this snapshot, propose removing it per [the adapter](https://magpie.apache.org/docs/adapters/harnesses/antigravity/#setup-isolated-lifecycle); never touch the user's other hooks or permission rules |
| Codex policy | `.codex/config.toml`, `.codex/rules/magpie.rules` | present only with `.codex/rules/magpie.rules` or a `hooks.PreToolUse` command in `.codex/config.toml` that starts agent-guard (`-m agent_guard`, or the older `agent_guard/__init__.py`); otherwise absent, even when the project has its own Codex settings. When present, identify Magpie-owned values separately from unrelated adopter Codex configuration |
| Doc section: `README.md` | `<repo-root>/README.md` | contains the `## Agent-assisted contribution (apache-magpie)` heading |
| Doc section: `AGENTS.md` | `<repo-root>/AGENTS.md` | contains the `## apache-magpie framework` heading |
| Doc section: `CONTRIBUTING.md` | `<repo-root>/CONTRIBUTING.md` | contains the adoption section (fallback layout) |
| Overrides directory | `<repo-root>/.apache-magpie-overrides/` | exists; count framework-scaffold files vs adopter-authored |
| `setup` skill itself | canonical `.agents/skills/magpie-setup/` + the `.claude`/`.github` relay symlinks to it | exists (this is the only committed framework skill) |
| Per-project pre-flight checker | `~/.cache/apache-magpie/preflight/projects/<key>/` (user scope; `magpie-python -P -m setup_preflight.layers` prints it as `project_checker_dir`) | exists. A snapshot install's checker lives here and serves this project only; remove the directory with the snapshot. Never touch the shared `~/.cache/apache-magpie/preflight/setup_preflight/`, which serves every other project. |

For the overrides directory: distinguish the
**framework-scaffold** files (`README.md`, `user.md` from
[`install.md` Step 9 / 9b](install.md)) from
**adopter-authored** files (e.g. `pr-management-triage.md`,
any `user.md` filled in beyond the scaffold). Also check
`git status -- .apache-magpie-overrides/` for **uncommitted
edits** — those are surfaced separately in Step 2.

## Step 2 — Surface the removal plan

Render the inventory as a single table so the user can read
the blast radius at a glance:

```text
The following will be REMOVED:

  Gitignored (no commit needed):
    .apache-magpie/                      (snapshot, ~N MB)
    .apache-magpie.local.lock
    .agents/skills/magpie-<skill-1>      → .apache-magpie/skills/<skill-1>/   (canonical)
    .agents/skills/magpie-<skill-2>      → ...
    .claude/skills/magpie-<skill-1>      → ../../.agents/skills/magpie-<skill-1>   (relay)
    .github/skills/magpie-<skill-1>      → ../../.agents/skills/magpie-<skill-1>   (relay)
    <holdout>/skills/magpie-<skill-1>    → ../../.agents/skills/magpie-<skill-1>   (relay; e.g. .windsurf/skills/, .goose/skills/ — only if present)
    .git/hooks/post-checkout              (if it contains the magpie recipe)
    .claude/hooks/agent-guard.py          (only if a previous framework version copied it)
    .claude/hooks/guards.d/               (only if a previous framework version collected it)
    .claude/settings.local.json           (hooks.PreToolUse entry removed; other keys kept)
    # Target dirs (per agents.md): canonical .agents/skills/, the
    #   .claude/skills/ + .github/skills/ relay pair, plus any present
    #   holdout — each carries one magpie-<n> entry per linked skill.

  Committed (will show in `git status`):
    .gitignore                            (the entries listed in install.md Step 7)
    README.md                             (the `## Agent-assisted contribution (apache-magpie)` section)
    AGENTS.md                             (the `## apache-magpie framework` section, if present)
    .agents/skills/magpie-setup/         (this skill itself — self-destructive; canonical copy)
    .claude/skills/magpie-setup          (relay symlink)
    .github/skills/magpie-setup          (relay symlink)
    .codex/config.toml                   (remove only Magpie-owned policy values)
    .codex/rules/magpie.rules            (Magpie-owned exec-policy)

The following will be PRESERVED:

    .apache-magpie.lock                 (the project's committed lock; belongs to `unadopt`, not `uninstall`)
    .apache-magpie-overrides/           (M file(s); pass `--purge-overrides` to remove)
    ~/.config/apache-magpie/user.md     (per-user; shared with other adopters on this machine — remove manually if this was your last adoption)
```

Surface the `~/.config/apache-magpie/user.md` line only if that
file is actually present on disk. If it is absent (or the
operator drove `user.md` resolution via
`$APACHE_MAGPIE_USER_CONFIG` / the legacy per-project location),
omit the line. The framework never touches the per-user file
regardless of `--purge-overrides` — it is shared across every
adopter project on the operator's machine and uninstalling from
*this* project does not imply they have stopped using
apache-magpie elsewhere.

If `--purge-overrides` was passed, move
`.apache-magpie-overrides/` into the *removed* section and
list its files explicitly so the adopter sees what custom
content is about to go.

If `git status -- .apache-magpie-overrides/` showed
uncommitted edits, prepend a **warning** above the table:

```text
⚠ Uncommitted edits in .apache-magpie-overrides/:
    <list of files>

  --purge-overrides would delete these along with the directory.
  Commit, stash, or copy them out before continuing.
```

If any `magpie-*` symlink in **any active target dir**
(canonical `.agents/skills/`, a holdout, or the `.claude/`/`.github/`
relay pair) resolves to a path **outside** the adoption — i.e. a
canonical entry that does not resolve into `<snapshot-dir>/`, a
relay that does not resolve through `.agents/skills/`, or an
adopter who committed a real skill at the same name post-adoption
— list it under a separate **Preserved (not framework-owned)**
subsection. The uninstall flow never deletes content it does not
own.

## Step 3 — Confirm

Ask the user to confirm the plan with a single structured
prompt (when the harness offers a structured-question tool
such as Claude Code's `AskUserQuestion`). Default selection
is **abort**, not proceed — destructive defaults bite.

Free-form chat is the fallback: paraphrase the plan, ask
"proceed with removal? (yes / no)", treat anything other
than `yes` as abort.

If `dry-run` was passed, skip the confirmation entirely and
stop after surfacing the plan.

## Step 4 — Execute removal in safe order

Run the deletions in the order below. The order matters:
artefacts that *depend* on others come out first, so a
half-completed uninstall never leaves a dangling symlink
pointing at a deleted snapshot.

1. **Framework-skill symlinks — in every active target dir.**
   For each entry in the inventory, `rm` the `magpie-*` symlink.
   Cover **every active target dir** ([`agents.md`](agents.md)),
   not just the `.claude/`/`.github/` pair — skipping
   `.agents/skills/` or a holdout would orphan its `magpie-*`
   links once the snapshot is removed in step 3.

   - **Canonical target (`.agents/skills/`)** — remove each
     `.agents/skills/magpie-<n>` (the link into the snapshot).
   - **Relay targets (`.claude/skills/`, `.github/skills/`, any
     present holdout)** — remove each `<target>/skills/magpie-<n>`
     (the relay into `.agents/skills/`).

   The target dirs themselves (`.agents/skills/`, `.claude/skills/`,
   `.github/skills/`, any holdout) are **adopter-owned** and **not
   removed by uninstall** — they may predate framework adoption and
   serve the adopter's own native skills too. Only the `magpie-*`
   entries come out, never the directory.

   Never touch a non-symlink at the same path.
2. **Post-checkout hook.** Remove only if its content matches
   the magpie recipe verbatim (i.e. the hook the install flow
   wrote — the two-part body that chains
   `~/.claude/scripts/sandbox-add-project-root.sh` (guarded by
   the `-x` test); older hooks additionally seeded
   `.claude/hooks/agent-guard.py` from the main checkout — see
   [`install.md` Step 10](install.md#step-10--worktree-aware-post-checkout-hook-fresh-only)
   for the exact text). If the hook contains additional adopter
   logic, surface that, leave the hook in place, and tell the
   user which lines to delete by hand. Hooks that still contain
   the obsolete `setup verify --auto-fix-symlinks` line
   (a Claude Code slash command that does not work from a shell
   hook — removed in a later framework release) should be
   replaced with the current Step 10 template.
3. **agent-guard leftovers.** Current installs put nothing here;
   these exist only on repos adopted before the guard moved to
   running from the install. `rm -f
   <repo-root>/.claude/hooks/agent-guard.py` and `rm -rf
   <repo-root>/.claude/hooks/guards.d/` — gitignored framework
   code, no `git rm` needed. If the adopter force-added their own
   guards under `guards.d/` (tracked via `git add -f`), surface
   them and `git rm` only those by name; do not delete an
   adopter-authored tracked guard silently. Leave the
   `.claude/hooks/` directory itself if it holds non-framework
   hooks. Remove the matching `hooks.PreToolUse` entry from
   `<repo-root>/.claude/settings.local.json` directly (idempotent
   merge, same file the adopt flow wrote it into). Unlike the
   committed `settings.json`, `settings.local.json` is gitignored and
   agent-writable, so no manual step is needed here.
   For the committed Codex policy: remove `magpie.rules` when it is
   stock, and remove `config.toml` only when it contains no unrelated
   keys. Otherwise surface a minimal patch that removes only the
   Magpie values and ask before applying it. Never alter Codex project
   trust.
   When the user-scope Antigravity guard points into this snapshot, follow
   [the Antigravity cleanup contract](https://magpie.apache.org/docs/adapters/harnesses/antigravity/#setup-isolated-lifecycle)
   before deleting the snapshot, so no hook points at a missing script.
   Preserve the user's unrelated hooks and permission rules.

   For Grok, remove only a repository-local
   `<repo-root>/.grok/hooks/magpie-agent-guard.json` when it matches the Magpie-owned hook shape.
   If that exact file is hand-edited, surface the diff before removal.
   Never delete `.grok/hooks/` itself when other files remain.
   Never remove unrelated `.grok/hooks/*`, modify `.grok/config.toml`, or change Grok's project-hook trust state.
   A repository uninstall does not uninstall or disable a user's marketplace `magpie-agent-guard` plugin; that plugin remains under the client's own plugin-manager lifecycle.

4. **Snapshot directory.** `rm -rf <snapshot-dir>/`, then the
   per-project pre-flight checker installed from it:
   `rm -rf <project_checker_dir>/` with the path `setup_preflight.layers`
   printed. Leave the shared `~/.cache/apache-magpie/preflight/` alone.
5. **Local lock.** `rm <local-lock>`.
6. **`.gitignore` entries.** Read `<repo-root>/.gitignore`,
   remove exactly the lines from
   [`install.md` Step 7](install.md) that are present, and leave
   any adopter-added entries (e.g. unrelated rules near the
   adoption block) untouched. Do not collapse blank lines —
   the diff stays minimal. **Exception:** leave `__pycache__/`
   and `*.pyc` in place — they are stock Python entries that
   most repos carry independently of the framework, so removing
   them would break the adopter's own Python ignores. Only drop
   them if they sit unambiguously inside the magpie-managed
   block (under the same comment header the install flow wrote)
   and the repo has no other Python sources.
7. **Doc sections.** For each of `README.md`, `AGENTS.md`,
   `CONTRIBUTING.md` that contains an adoption section,
   remove the section. The boundaries are the section
   heading (e.g. `## Agent-assisted contribution (apache-
   magpie)`) and the next `##`-level heading (or EOF).
   Surface the proposed diff (`git diff` form) to the user
   before writing; one batched confirmation for the whole
   doc set, not per file.
8. **Overrides directory** *(only if `--purge-overrides`)*.
   `git rm -r .apache-magpie-overrides/`.
9. **`setup` skill itself.** `git rm -r` the canonical copy
   `.agents/skills/magpie-setup/` and its relay symlinks
   `.claude/skills/magpie-setup` and `.github/skills/magpie-setup`.
   After this step the running skill has deleted its own committed
   source. Future invocations of `setup` will
   resolve to nothing — the adopter has to re-run the
   install recipe in
   [`docs/setup/install-recipes.md`](https://magpie.apache.org/docs/quick-start/other-install-methods/)
   to set the framework back up. **The committed lock is untouched
   by any of this** — see [Committed default set](#committed-default-set)
   below.

Each step is independently surfaced as it runs (one
`✓ Removed <path>` line per artefact), so a mid-flow abort
leaves a clean record of what made it out.

## Committed default set

If `.claude/settings.json` commits the block described in
[`adopt.md` § Merge rules](adopt.md#merge-rules), remove **only** what
`setup adopt` added:

- Delete the floor entries from `enabledPlugins` — the plugins named by
  `.apache-magpie.lock`'s `plugins` list, in floor order, each as
  `<plugin>@apache-magpie`. That list is **seeded** with
  `magpie-setup@apache-magpie`, `magpie-utilities@apache-magpie`,
  `magpie-agent-guard@apache-magpie`, `magpie-vetted-ops@apache-magpie`,
  in that order; a project whose maintainers enlarged the floor has more,
  so read the lock rather than assuming a count. (No lock to read — the
  project un-adopted but kept the block — leaves the seeded four.) Keep every other entry untouched,
  whether it is a Magpie plugin outside the floor or another vendor's
  plugin.
- Delete the `apache-magpie` entry from `extraKnownMarketplaces`. Keep any
  other marketplace entry untouched.
- Delete the `mcp__…` entries of `permissions.allow` that
  [`family-mcp-allows.json`](setup_preflight/family-mcp-allows.json) derives for the lock's
  families (read them before the lock goes). Keep every other allow.
- If removing its members leaves `enabledPlugins` or
  `extraKnownMarketplaces` empty, remove that now-empty key too.
- **Never delete `.claude/settings.json` itself, and never touch anything
  else: no other top-level key, no other allow entry.** The settings file belongs to the
  project, not to Magpie.

This mirrors the existing rule that `.apache-magpie-overrides/` is preserved
by default: uninstall reverses Magpie's own additions, not the project's
configuration. [`unadopt`](adopt.md#unadopt) removes this same block for the
same reason — the derived wiring is harmless to clean up from either
direction, so both reversals do it.

**The lock belongs to `unadopt`, not `uninstall`.** Unlike the derived
wiring above, `.apache-magpie.lock` itself is not something both
reversals share:

- **`unadopt`** removes `.apache-magpie.lock` along with the
  `extraKnownMarketplaces` and `enabledPlugins` entries derived from
  it. The project is withdrawing its floor; that is a committed
  recommendation and it goes.
- **`uninstall`** leaves `.apache-magpie.lock` exactly where it is. The
  project's floor is not this machine's install, and removing Magpie
  from your agent says nothing about what the project recommends to
  everyone else.

Say which one you did, and say what it did *not* touch.

## Step 5 — Sanity check

After the deletions, verify the post-state:

- `<snapshot-dir>/` does not exist.
- `<local-lock>` does not exist.
- `<committed-lock>` (`.apache-magpie.lock`) still exists, unchanged —
  `uninstall` never removes it.
- No `magpie-*` symlinks remain in **any active target dir**
  (canonical `.agents/skills/`, the `.claude/`/`.github/` relay
  pair, or any holdout) — neither dangling canonical links into
  the removed `<snapshot-dir>/` nor relays into the now-empty
  `.agents/skills/`.
- `.gitignore` no longer contains the magpie entries.
- The agent-guard `hooks.PreToolUse` entry in
  `.claude/settings.local.json` is gone, and no leftover
  `.claude/hooks/agent-guard.py` / `guards.d/` remain (save any
  adopter-authored guards the user chose to keep). An installed
  `magpie-agent-guard` plugin is untouched and still active — it
  is not part of this repository's adoption.
- Magpie-owned Codex policy is gone while unrelated `.codex`
  configuration remains.
- The doc sections are gone from the affected files.
- `.agents/skills/magpie-setup/` and its `.claude`/`.github`
  relays do not exist.
- If `--purge-overrides`: `.apache-magpie-overrides/` does
  not exist.
- If *not* `--purge-overrides`:
  `.apache-magpie-overrides/` does exist (unchanged).

Any ✗ here is a bug — surface it and stop.

## Output to the user

A summary of what was removed + what remains:

```text
✓ Snapshot removed:        .apache-magpie/
✓ Local lock removed:      .apache-magpie.local.lock
✓ Symlinks removed:        <count> across every active target dir — canonical .agents/skills/ + the .claude/skills/ + .github/skills/ relay pair + any present holdout
✓ Post-checkout hook:      removed (or: preserved — contained extra adopter logic)
✓ Doc sections removed:    README.md[, AGENTS.md][, CONTRIBUTING.md]
✓ .gitignore cleaned:      <N> entries removed
✓ setup skill:     removed (this skill self-destructed)

Preserved:
  .apache-magpie.lock   (the project's committed lock — belongs to `unadopt`, not `uninstall`)
  .apache-magpie-overrides/   (M files; pass `--purge-overrides` to remove)
  ~/.config/apache-magpie/user.md   (per-user; shared with other adopters on this machine — remove manually if this was your last adoption)
  .agents/skills/, .claude/skills/, .github/skills/   (target dirs — adopter-owned; only the magpie-* entries were removed)
  <list of any non-magpie-owned content the plan flagged>

Staged for commit (you'll see in `git status`):
  M  .gitignore
  M  README.md
  M  AGENTS.md             (if section was present)
  D  .agents/skills/magpie-setup/...   (+ .claude/.github relay symlinks)

To set the framework back up later: follow docs/setup/install-recipes.md in
the framework repo at https://github.com/apache/magpie — the committed
`.apache-magpie.lock` is still here, so a fresh install reads it and
re-fetches the same pin.
```

Suggest the user open the diff (`git diff --cached`) before
committing — the uninstall flow's `.gitignore` edit and the
`README.md` / `AGENTS.md` patches are the most likely to
need a human re-read.

## Hard rules

- **Never delete what the install flow did not install.**
  Symlinks pointing outside `<snapshot-dir>/`, hooks with
  custom adopter logic, `.gitignore` entries not in the
  adopt template, and content at any of the doc-section
  paths that isn't bounded by the adoption heading — all
  preserved + flagged.
- **Never silently delete `.apache-magpie-overrides/`.**
  The default is preserve. `--purge-overrides` is opt-in and
  requires an additional confirmation if uncommitted edits
  are present.
- **Always surface the plan before writing.** No
  `--yes`-style auto-apply flag. Destructive defaults bite;
  the one-confirmation gate is the framework's user-trust
  invariant (see
  [Hard rules in `SKILL.md`](SKILL.md#golden-rules)).
- **Removal order is fixed.** Symlinks before snapshot,
  doc-section patches before `.gitignore` edit, overrides
  directory (if purged) before the `setup` skill itself. The
  order guarantees no intermediate state has a dangling
  reference.
- **The lock belongs to `unadopt`, not `uninstall`.** Never
  remove `.apache-magpie.lock` here. The project's floor is a
  committed recommendation for every contributor, not a record of
  this machine's install — see
  [Committed default set](#committed-default-set).

## Failure modes

- **`<committed-lock>` missing** → repo not adopted. Stop
  with a pointer at `setup install`.
- **`<snapshot-dir>/` contains committed content**
  (anti-pattern: adopter put real files inside the
  gitignored snapshot path before adoption) → surface, do
  not `rm -rf`, ask the user to relocate the content first.
- **Symlink target resolves outside `<snapshot-dir>/`** →
  preserved + flagged in Step 2. The install flow never
  installs such symlinks; the adopter created it post-
  adoption.
- **Post-checkout hook has extra logic** → preserved; the
  uninstall flow names the line to remove by hand.
- **`.gitignore` entry overlaps adopter rules** (e.g. the
  adopter also has `/.apache-magpie/foo` for unrelated
  reasons) → only the exact adopt-template lines are
  removed; adopter rules stay.
- **Stock Python entries (`__pycache__/`, `*.pyc`)** → left
  in place by default per Step 5; they predate adoption in
  most repos, so removing them would break the adopter's own
  Python ignores.
- **Adopter ran `unadopt` or `uninstall` then realised they
  wanted to keep override content** → the override directory
  was preserved by default; if they passed `--purge-overrides`
  and confirmed past the uncommitted-edits warning, the only
  recourse is `git restore` from a pre-removal commit. The
  flow makes this expensive on purpose.
- **`setup` skill resolution fails after self-
  removal** → expected. Setting the framework back up goes via
  the install recipe in
  [`docs/setup/install-recipes.md`](https://magpie.apache.org/docs/quick-start/other-install-methods/),
  not via the now-deleted skill.
