<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Adoption & setup
status: stable
kind: feature
mode: infra
source: >
  README.md § How adoption works / Adopting the framework / Maintenance.
  Implemented by the setup family (setup and siblings), the
  plugins/magpie-setup/hooks/ drift-check mod, and the
  snapshot + agentic-override model.
acceptance:
  - The default install a fresh adopter is offered is the marketplace
    plugin; the snapshot install below is proposed only where a marketplace
    cannot reach (no plugin mechanism, signed artefact needed, committed pin
    wanted).
  - Installing and adopting are separate acts and are never conflated.
    An install touches only the invoking user's agent and writes nothing
    to the repo; it never proposes a repo-side artefact, on any harness,
    and a declined-or-absent repo side is a finished install. Adoption is
    the maintainer act of committing the repo's recommended default
    plugin set and its overrides store for every contributor, reached
    only through `setup adopt` and only on an explicit decision.
  - >-
    A repo's committed default set is a floor, never a ceiling: it does
    not limit what a contributor may install, and using Magpie on a repo
    that has not adopted it is a first-class path, not a degraded one.
  - On the pinned-snapshot fallback, an adopter commits exactly one
    skill (setup); everything else is a gitignored snapshot plus
    committed override + lock files. On the default marketplace
    install, nothing is committed to the repo at all.
  - >-
    The committed lock records the install method, and what it records is
    method-dependent. On the three snapshot methods it is a pin — URL + ref —
    so a fresh clone re-installs the same framework version. On
    `method: marketplace` it is a floor, not a pin: URL, `min_version` and a
    plugin list, with no `ref`, and a fresh clone is brought up to that
    minimum and never held down to it.
  - Drift between the committed pin and the local install is detected and
    surfaced with an upgrade proposal, or with a full re-install proposal
    when the local install's method or URL differs from the pin.
  - A personal config layer supplies per-person overrides that layer above
    the committed `.apache-magpie-overrides/`, cannot weaken the safety
    baseline, and can be ignored for a single run via a one-shot default
    switch. In an adopted repository (one with a committed
    `.apache-magpie.lock`) it is the gitignored `<repo>/.apache-magpie-local/`.
    In a repository that has not adopted Magpie it is
    `<git-common-dir>/apache-magpie/` — inside the git directory, never the
    working tree, so a project that has not adopted Magpie stores nothing in
    its tree, needs no ignore entry, and shares one layer across all its
    worktrees; outside a git repository such a project has no personal
    layer. The git common directory is read from `.git` (directory, or a
    `gitdir:` file plus its `commondir`) without spawning git, and a read
    never creates the layer. The rule lives in
    `setup_preflight/layers.py`, duplicated (with identical test vectors and
    an AST identity test) in each tool that resolves config.
  - >-
    A linked worktree (`git worktree add`) of an adopted repository has no
    `.apache-magpie-local/` of its own, since the directory is gitignored.
    Its personal layers are its own `.apache-magpie-local/`, then the main
    checkout's when that exists, per file, first match wins
    (`personal_layers`), and its write target (`personal_dir`) is its own
    directory if it holds configuration, else the main checkout's if that
    exists, else its own. A layer holding only bookkeeping
    (`layers.BOOKKEEPING`: `reconciled.json`, the pre-flight cache, `run/`, a
    checker copy, and any dot-file) never takes over as the configuration
    layer, in every copy of the layer rule, so `setup config` run from a
    worktree still writes to the main checkout's layer; one that cannot be
    listed counts as holding configuration (#2372).
    Bookkeeping is written elsewhere: `layers.stamp_dir` (printed by
    `setup_preflight.layers`) is this checkout's own `.apache-magpie-local/`
    in an adopted project, also in a linked worktree, whose sandbox may only
    read the main checkout's, and `personal_dir` otherwise. Every
    `reconciled.json` reader merges the personal layers
    (`layers.merged_stamp`): each top-level key, and each entry of a block,
    comes from the first layer holding it, so a worktree's own stamp adds to
    its main checkout's instead of hiding it; `isolated_setup`
    (`layers.WHOLE_BLOCKS`) comes whole, and running the install or update
    skill in a worktree ends an inherited opt-out there only. An unadopted
    repository's legacy in-tree stamp is never merged, only read whole when
    no other layer has a stamp. Writers add only their own entries, through
    a dot-named temporary file of their own (`layers.write_atomic`), as the
    pre-flight cache is written too. The main checkout is found by reading files only
    (`main_worktree`: the common git directory is named `.git` and is its
    parent's `.git` directory; a main checkout, a bare repository, a
    submodule or no repository has none). It is located from the
    worktree's `.git` file, which a sandboxed agent can rewrite; that only
    selects configuration the agent could already write into the
    worktree's own directory, so it grants no new capability. The
    container gateway's run directory and the sandbox-lint exemption do
    not fall back: they stay per worktree. An unadopted repository needs
    no fallback, since its git-directory home is already shared.
  - >-
    `config` writes only the personal layer: on an unadopted repository
    `<git-common-dir>/apache-magpie/` (located with
    `magpie-python -P -m setup_preflight.layers`), nothing in the working tree and no `.git/info/exclude`
    line; on an adopted one `.apache-magpie-local/` (the main checkout's,
    from a linked worktree that has none). Only `adopt` creates
    `.apache-magpie-local/`, its `.gitignore` entry and
    `.apache-magpie-overrides/` in a working tree; it promotes from the
    pre-adoption personal layer and proposes moving what stays personal
    into `.apache-magpie-local/`. `worktree-init` copies or links no
    personal config: the fallback covers it.
  - >-
    Every skill's pre-flight runs the checker with
    `PYTHONPATH="$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' "$HOME/.cache/apache-magpie/preflight" projects setup_preflight root-id)"`
    and `magpie-python -P`, so the copy is found only under the per-user
    `~/.cache/apache-magpie/preflight/`, with or without version control:
    the project's own `projects/<key>/` copy when it has one whose
    `root-id` (the resolved root's `st_dev` and `st_ino`, written at
    install) still matches, so a tree recreated at the same path does not
    inherit it
    (`layers.project_checker_home`, `<key>` the first 16 hex digits of the
    SHA-256 of the project root's resolved path), else the shared
    `checker_dir` (`layers.checker_home`; `layers.import_dir` names the
    pick). The `magpie-python -I` that picks the directory uses the standard
    library alone, so choosing runs no project code. Pre-flight imports
    the checker only from outside the opened project: `-P` keeps the
    working tree off `sys.path`, and no directory inside the project is on
    `PYTHONPATH` — not `.apache-magpie-local/` (adopted or legacy), and
    not the project's `.git/` or `.svn/`, which a Subversion checkout or a
    tarball can carry as plain files. The shared directory takes a copy
    only from a known framework location; a copy from inside a project (a
    pinned snapshot) or anywhere else goes to that project's own
    directory (`layers.checker_install_dir`, symlinks resolved, failing
    closed), so a crafted tree reaches no other project, and `uninstall`
    removes it with the snapshot.
    `tools/setup-preflight/tests/test_layers.py`
    runs the block's command in a git repository, a Subversion working
    copy and a directory with no version control, and checks that a
    planted `setup_preflight/` in the working tree, or in a `.git/` or
    `.svn/` shipped inside it, is never imported, and that a crafted
    snapshot installed for its own tree does not change what another
    project imports. The project-verdict
    cache is keyed on the checkout, since worktrees may share one
    personal layer.
  - >-
    An unadopted repository that still has an in-tree
    `.apache-magpie-local/` keeps working: it is read after the personal
    layer. The pre-flight reports it as the project-scope finding
    `legacy-local-dir` (rules section `step-12`), whose rules propose — with
    explicit confirmation, never silently — moving its contents into the
    git-directory home and removing the `/.apache-magpie-local/` line from
    `.git/info/exclude`.
  - >-
    A marketplace install never writes the committed default-set block or
    scaffolds `.apache-magpie-overrides/`, and never offers to: those are
    adoption, reached only through `setup adopt`. The install recap names
    `/magpie-setup:setup adopt` once, and only when the user asks or says something
    that means it.
  - A marketplace install that wrote nothing to the repo is a complete
    install; neither the recap nor verify describes the result as incomplete
    or partial.
  - >-
    The install recap and every marketplace upgrade point at the companion
    packages (`docs/setup/companion-skills.md`) that pair with an installed
    family, are available on the detected agent and are not already on the
    machine. The commands are printed, never run; each `<id> <agent>` pair
    is offered once, recorded in `~/.cache/apache-magpie/companions-offered`
    outside every repository, so the record never marks a project as
    configured.
    For an ASF project (the resolved `project.md` names
    `organization: ASF`) the same recap and upgrade also offer the Apache
    Incubator's marketplace: the skills the ASF catalogue
    (`organizations/ASF/skill-sources.md`) lists for the agent, minus those
    already installed, with the add command and `<skill>@apache-incubator`,
    printed and never run, saying that a marketplace install tracks
    `apache/incubator`'s default branch with no pin Magpie verified,
    recorded as `apache-incubator <agent>`. A
    pinned-snapshot update points once at that catalogue and
    `setup skill-sources` instead (`apache-incubator snapshot`).
  - >-
    The default-set floor is seeded with four plugins (`magpie-setup`,
    `magpie-utilities`, `magpie-agent-guard`, `magpie-vetted-ops`) and never grows
    automatically — not to match which other families this maintainer
    installed, and never to include a maintainer-only family. It is enlarged
    only when the maintainer explicitly asks, and every surface that reads
    it — the derived wiring, verify, uninstall, unadopt — reads the lock's
    `plugins` list in floor order rather than a fixed count.
    A floor that lists any of `magpie-security`, `magpie-setup`, `magpie-pr-management`,
    `magpie-release-management`, `magpie-contributor-growth`, `magpie-repo-health` or `magpie-utilities`
    also lists `magpie-security-tools`, where the framework tools those families run ship,
    so the default floor carries five plugins (#1787, #2833).
  - >-
    `magpie-contributor-growth` is not adoptable by default: `adopt`
    explains the gaming risk of committed contributor-growth
    configuration, recommends a personal install, and adds the family only
    when the maintainer insists and explicitly accepts the quoted risk,
    recording the acceptance as a comment above the entry in
    `.apache-magpie.lock`. Its configuration files are never promoted or
    scaffolded into `.apache-magpie-overrides/`, adopted or not.
  - Writing the committed default-set block runs
    `setup_preflight.settings_merge` from the copied pre-flight package,
    whose `family-mcp-allows.json` ships inside the package. It touches
    only `extraKnownMarketplaces`, `enabledPlugins` and the derived
    `mcp__…` entries of `permissions.allow` (the MCP tools the adopted
    families call, from
    `skills/setup/setup_preflight/family-mcp-allows.json`, which lists only
    tools that read one named item or report state — a tool that
    sends, posts, deletes, creates a draft, or searches a whole mailbox or
    list stays behind the harness prompt) in `.claude/settings.json`,
    preserves every other top-level key and an existing `apache-magpie`
    marketplace definition, adds only the floor members missing from an
    existing `enabledPlugins` and removes nothing, creates the file with
    the marketplace and plugin keys and adds `permissions.allow` only when
    derived MCP tools exist, preserves an existing file's mode and
    non-ASCII values, writes nothing when the merge adds nothing, reports
    the effective marketplace as `marketplace_repo` (the lock's `url` or
    an existing `apache-magpie` definition's `repo`) and refuses any value
    other than `apache/magpie` until `--accept-marketplace` confirms it,
    refuses a `plugins:` entry the `apache/magpie` marketplace does not
    ship rather than enabling it (the lock is a committed file anyone can
    edit), refuses to rewrite a settings file that does not parse, and
    stages only the file it wrote — never commits it. Under the secure
    setup, where the harness and the committed
    `Edit(.claude/settings.json)` deny keep the file unwritable, `adopt`
    reports the merge and the diff and hands the `--write` to the
    maintainer as one command that runs only code the sandbox cannot write
    (the installed plugin's own copy, denied to the agent's edit tools, or
    the in-tree package once `git status` and
    `git diff origin/main -- tools/setup-preflight/ plugins/magpie-setup/skills/setup/setup_preflight/`
    show it unmodified), or a reviewed JSON file to copy into place —
    never the sandbox-writable pre-flight copy and never a sandbox bypass.
    `adopt` checks the external CLI's
    result against the merge rules before the merge runs, comparing with
    and restoring from the scratch pre-run copy it took, never with
    `git diff` or `git checkout`, which mix an adopter's own uncommitted
    edits into the CLI's change or revert the CLI's entries unread; when
    the CLI violates a rule it restores that copy, or deletes the file the
    CLI created, reports the finding and does not stage it. On the create
    path it shows the new file with `git diff --no-index`, since `git diff`
    does not see an untracked file.
  - verify reports an absent committed default-set block through the
    non-fault glyph with an empty `missing` list, reports every floor
    member present as current and equally non-faulting, reports
    some-but-not-all floor members present as stale, the one fault this
    check raises, naming the missing members in floor order with a repair
    offer, and gives an entry naming a plugin the marketplace no longer
    ships the same drift treatment.
  - uninstall removes only the floor entries named by the lock's `plugins`
    list from `enabledPlugins` and the `apache-magpie` entry from
    `extraKnownMarketplaces`, keeps every other plugin and marketplace entry
    untouched, drops either key left empty by the removal, and never deletes
    `.claude/settings.json` — nor `.apache-magpie.lock`, which only unadopt
    removes.
  - docs/quick-start.md and docs/setup/marketplace.md both state that the
    committed default-set block is optional and not a prerequisite to using
    the plugins in the repo.
  - Every skill carries a generated `surface_hash:` fingerprint of its
    `requires_config:` list and its structural anchors (step headings,
    golden-rule names), spanning the skill's own `SKILL.md` and every
    sibling `*.md` detail file in its directory, each anchor tagged with
    the file it came from; the field is written only by a prek hook and is
    never hand-edited.
  - >-
    The reconciliation stamp this fingerprint is checked against applies to
    every adopted or configured project, any install method: an adopted
    project's stamp lives in the committed lock's `reconciled:` block, a
    configured project's identical stamp lives in `reconciled.json` in the
    personal layer (`.apache-magpie-local/` when adopted,
    `<git-common-dir>/apache-magpie/` otherwise, read from a legacy in-tree
    `.apache-magpie-local/` as a fallback), alongside the pre-flight's
    project-verdict cache, which is written only into a personal layer that
    already exists; a project that has neither
    configured nor adopted anything carries no stamp at all.
  - A skill whose own hash differs from its stamped entry says whether a
    `requires_config` entry stopped resolving or a structural anchor moved,
    and proposes `/magpie-setup:setup config` or a re-anchor accordingly; the
    one-time `/magpie-setup:setup reconcile` sweep is offered only when no
    `reconciled:` block exists in either store, never merely because a
    stamp that does exist fails to name this skill.
  - A declined per-skill finding or a declined whole-project sweep is
    recorded the moment it is shown, not on a decline the always-on
    pre-flight check never waits for, and does not return until the hash
    (or, for the sweep, the version) moves again. `/magpie-setup:setup
    reconcile`, which does block for a real confirmation, records on
    decline instead.
  - >-
    `/magpie-setup:setup config` never writes a `skills` entry into the committed
    lock; on an adopted project it records only the per-machine
    `acknowledged.skills` fact, and only for a skill whose missing
    configuration that run actually wrote. `/magpie-setup:setup adopt` migrates
    the committed-scope entries of an existing local stamp's `skills` map
    into the lock (personal-only entries stay local), and
    `/magpie-setup:setup unadopt` migrates it back before removing the lock.
    `/magpie-setup:setup update` runs the
    `requires_config` check before writing the stamp, so it never stamps a
    false clean.
  - The shared pre-flight block never reads the marketplace clone on any
    branch; `/magpie-setup:setup verify` is the only surface that compares
    installed plugin versions against it, dev segment included, and reports
    an unreadable clone as "could not check" rather than "up to date".
  - >-
    `setup.verify_interval_days` resolves project → organization →
    framework, defaults to 14, and 0 disables the periodic
    `/magpie-setup:setup verify` suggestion the shared pre-flight block's last
    step makes.
---

# Adoption & setup

## What it does

Gets the framework in front of an adopter and keeps it current. The
**default install is the marketplace plugin**
([`marketplace-distribution.md`](marketplace-distribution.md)) — per machine,
nothing in the repo. This surface is the **fallback and the repo-side half**:
a **snapshot + agentic-override** model — one committed bootstrap skill, a
gitignored framework snapshot (a build artefact, never committed),
gitignored skill symlinks, and committed agent-readable override files —
for agents with no plugin mechanism, adopters who need the signed ASF source
artefact, and projects that want every contributor and CI job pinned to one
committed version with drift detection.

## Where it lives

- Plugin: `plugins/magpie-setup/`, the setup family, with its docs in `docs/setup/`; every skill under its `skills/`, and each skill's eval suite, maps here.
- Skill: `setup` (install, config, adopt/unadopt, verify, update,
  override, reconcile — the one-time project-wide reconciliation sweep) at
  `plugins/magpie-setup/skills/setup/`: one `SKILL.md` plus a sibling
  detail file per sub-action (`install.md`, `config.md`, `adopt.md`,
  `update.md`, `verify.md`, `reconcile.md`, `locks.md`, …), and
  `unknown-subaction.md`, read only when the first argument names no
  sub-action (#2505).
  `skills/setup` is the flat-tree mirror symlink, like every other skill's
  `skills/<dir>`; the sibling setup skills below live beside it under
  `plugins/magpie-setup/skills/`.
- Pre-flight checker: the `setup_preflight` package ships inside the
  `magpie-setup` plugin at `plugins/magpie-setup/skills/setup/setup_preflight/`
  (#1409), so a marketplace-only adopter has a copy to install.
  `tools/setup-preflight/` stays the uv workspace member that carries its
  tests and CI job; its `src/setup_preflight` is a symlink inward to the
  plugin's package, and `check-family-plugins.py` fails when the package
  leaves the plugin or the mirror link drifts.
  The package also carries `isolated_verify`, the read-only checker
  `setup-isolated-setup-verify` runs for its mechanical checks, so it ships
  wherever the pre-flight checker does.
  It also carries `local_families`, whose `candidates` / `record`
  commands back the keep-or-hide question for families enabled for the
  user but not adopted (#2373; tests in
  `tools/setup-preflight/tests/test_local_families.py`).
  It also carries `attribution`, whose `check` / `merge` commands let
  `setup-upgrade` set Claude Code's `attribution.commit` in each worktree's
  `.claude/settings.local.json` to the trailer of the resolved
  commit-attribution convention (fixed strings only; `custom` is left to the
  user). Where Claude Code's built-in `sec-default` mod is seated (the
  session showed the "hook was skipped" line), `merge --hook-off` also sets
  the `magpie-utilities` `attribution_hook` option to false, so its
  `attribution.text` hook is not registered (tests in
  `tools/setup-preflight/tests/test_attribution.py`).
  It also checks user-scope isolated-setup script copies against
  `tools/agent-isolation/shipped-hashes.json` (`isolated-setup-stale-scripts`
  in `step-11`), including copies unreadable from inside the sandbox even when
  none are stale. It gates repeats via the acknowledged stale and unreadable
  sets, supporting
  `record-keep-script-edits` per copy path and hash, and counting stale
  copies toward `upgrade.isolated_summary()` attention (tests in
  `tools/setup-preflight/tests/test_shipped_hashes.py`).
  It also carries `user_write` (`setup-user-write`, #2842), which install Step 9b runs to place the personal `user.md` from `plugins/magpie-setup/templates/user.md`.
  It never overwrites, refuses a symlink, and creates the parent at 0700 and the file at 0600 (tests in `tools/setup-preflight/tests/test_user_write.py`).
  It also carries `scaffold` (`setup-scaffold`, #2836), which install Step 9 runs to copy the project template's top-level files into `.apache-magpie-overrides/` once.
  It never overwrites and refuses a symlink in the template or at the destination.
  It excludes `user.md`, the personal contributor-growth files and `workflows/` by default (tests in `tools/setup-preflight/tests/test_scaffold.py`).
  It also carries `lock_write` (`setup-lock-write`, #2833), which adopt Step 2 runs: first without `--write`, then with it after the user confirms the report.
  It writes only the marketplace floor, preserves the `reconciled:` block and the plugin comment lines, and reports `comments_dropped` / `comment_lines_dropped`.
  It refuses to lower `min_version`, a floor without `magpie-setup` or `magpie-vetted-ops` (or without `magpie-security-tools` when a family needs it), and a plugin or marketplace the shipped catalog does not allow (tests in `tools/setup-preflight/tests/test_lock_write.py`).
- Project templates: `plugins/magpie-setup/templates/` (#1410), the
  scaffold `setup config` copies adopter configuration from.
  `projects/_template` is a symlink to it, so older paths keep resolving;
  `check-family-plugins.py` fails when the templates leave the plugin or
  that link drifts.
- Skills: `setup-isolated-setup-install` / `-update` / `-verify` / `-doctor`
  (the sandbox harness; `-doctor` probes live restrictions — SSH agent /
  Yubikey reachability, localhost port binding, filesystem restrictions),
  `setup-override-upstream` (promote a stabilised override into a
  framework PR), `setup-shared-config-sync`.
- Skill: `setup-welcome-guide` (`/magpie-setup:welcome-guide [<family>]`) —
  shows a welcome guide from `setup_preflight/guides/` verbatim through
  `magpie-python -P -m setup_preflight.welcome show`, lists the guides that ship for
  an unknown name, and runs `welcome enable` only when asked to bring a
  guide back. The `setup welcome` sub-action is an alias for it.
  Under Claude Code, `plugins/magpie-setup/hooks/welcome-guide-command.ts`, registered from `drift-check.ts`,
  adds a zero-token `/magpie-welcome-guide [<family> | list | enable <family>]` command (#2779).
  It runs `launcher/magpie-python -P -m setup_preflight.welcome` (`show --family general` when no argument is given) with a 30-second timeout and no model turn.
  It accepts only a lowercase family token and prints a usage line for anything else (#2952).
- Skill: `setup-detect-harness` — runs the standalone
  `plugins/magpie-setup/skills/setup/setup_preflight/harness.py` helper.
  The setup family makes it available before project configuration.
- Skill: `setup-status` — renders a Markdown adoption dashboard: install
  method and pin, drift between local and committed locks, which skills
  are wired in the current repo.
  Its `local_overrides` field reports where the personal layer is
  (`in-tree`, `main-checkout`, `git-dir` or `none`), every personal
  directory read, and a `legacy_in_tree` flag for an old in-tree
  `.apache-magpie-local/` in an unadopted repo; `local_overrides_ignored`
  is `null` when unadopted, since the git-directory home needs no ignore
  entry.
- Skill: `setup-upgrade` (`/magpie-setup:upgrade`, snapshot
  `/magpie-setup-upgrade`; renamed from `complete-upgrade`) — the one
  upgrade command, triggered by "upgrade magpie".
  It first checks the `magpie-python` launcher in plain shell
  (`magpie-python -c pass` and `--launcher-version` against the plugin's own
  copy): a missing launcher, or one that exits 2, gets `launcher.md`'s
  commands for the user's own terminal (`uv python install 3.14`, then the
  install from the plugin directory, or on a snapshot or checkout from
  `apache/magpie` at the lock's `ref` only when it matches the local copy) and
  the run stops; another version goes under *Run these yourself* (#2477).
  Phase 1 moves the version
  when it has to: on a pinned snapshot behind the committed lock, or a
  marketplace install with a newer version and an explicit upgrade request, it
  runs `setup update` (renamed from `setup upgrade`; the old sub-action name
  routes here) under that flow's own rules; after a marketplace update it asks
  for a restart and a second run. Phase 2 gathers
  the state of this machine and project from `magpie-python -P -m setup_preflight.upgrade gather`
  (read-only JSON: `layers`, `configured`, `install` branch, `listing_known`,
  project-scope findings, `shadowed` personal files, and `isolated` with
  `state`, `changed`, `due`, `attention`) and reads only the catalogue sections
  that summary calls for — the isolated-setup catalogues only when
  `isolated.attention` is true; a checker copy without `gather` reads them all —
  then shows one plan grouped **Fix**,
  **Update**, **Add**, **Check** (one line per item, `[bypass]` prefix when
  `dangerouslyDisableSandbox: true` is needed), and applies only the approved
  items, one Bash call each.
  `gather` runs the harness plugin listing only for a marketplace install or a
  repository with no lock, the only cases that read it, and always reads a
  listing passed with `--plugin-list`; on a framework checkout or pinned
  snapshot it runs none, since inside the sandbox the listing reaches for the
  harness's API (#2390).
  Text only some runs need sits in siblings the body points at with their
  trigger (`gather-fallbacks.md`, `isolated-setup.md`, `script-copies.md`,
  `move-the-version.md`, `other-harnesses.md`, `settings-items.md`, `launcher.md`,
  and `hard-lines.md` for an item a hard line blocks), and the plan layout
  every plan reads in `plan-format.md`, so a routine run opens none of the
  conditional files; a `pointer-routing` eval
  suite proves each pointer (#2464, #2505, #2517).
  Trigger: the session-start hook prints `Apache Magpie updated (<old> -> <new>)`
  when the installed version moves forward, once per version through its
  `magpie-plugin-version` marker. The marker is one per user and shared by
  every session, so it only moves forward (PEP 440 order, a dev build before
  its release): an older version starting after a newer one neither
  announces nor rewinds it; a version that does not parse falls back to
  any change.
  Every skill's pre-flight also raises `upgrade-pending` (rules section
  `step-15`) while the running Magpie version differs from the project's
  baseline: the personal stamp's `upgraded.version`, else its `version`, else
  the committed lock's `reconciled.version`. The running version comes from the
  plugin the calling skill was loaded from (`MAGPIE_SKILL_DIR`, set by the
  pre-flight block, read from the manifest above it, and trusted only under a
  known framework install; a variable so an older checker ignores it), else
  the harness plugin listing, else the hook's `magpie-plugin-version` marker
  (Claude Code plugin data directory, or `$XDG_STATE_HOME/magpie`), which is
  shared by every session of the user. It is
  skipped on snapshot methods (the `step-2` drift finding covers them) and on
  `method: local`, and when either version is unknown. The skill asks
  "upgrade now?" on every run, with no suppression on a decline, until
  `magpie-python -P -m setup_preflight.upgrade record` writes `upgraded`
  (`version`, `at`) to the personal layer's `reconciled.json` after an approved
  run.
  The pre-flight also raises the machine-scope `launcher-outdated` finding
  (`setup_preflight/python_runtime.py`) when the `magpie-python` on `PATH`
  reports a `--launcher-version` other than the one this checker ships, and
  its rules propose `/magpie-setup:upgrade` and never write the launcher;
  when the launcher is missing the pre-flight command cannot start at all,
  and the block's rules send the user to `/magpie-setup:upgrade` (#2477).
  The shipped launcher is version 9 (`LAUNCHER_VERSION` in
  `python_runtime.py`, kept equal to the script's
  `MAGPIE_PYTHON_LAUNCHER_VERSION` by a test): it asks uv with
  `--no-config --no-cache`, and when `uv python list` itself fails it prints
  uv's own error and exits 2 rather than reporting Python 3.14 as not
  installed (#2656); it resolves paths with the system's own `realpath`.
  It refuses a uv found in the project or in a cache or temporary directory, even when it is a link out of it, and starts uv with a `PATH` without those directories;
  the project the harness names (`CLAUDE_PROJECT_DIR`, `GROK_WORKSPACE_ROOT`) counts as the project too, wherever the launcher starts.
  Where a sandbox lets `cd -P` in but denies getcwd (macOS Seatbelt),
  it keeps every sandbox-writable directory on its list under the name it was given,
  prints no `pwd` error, and refuses with exit 2 when the launch directory itself does not resolve to an absolute path;
  it takes home as resolved only when the answer is home itself (`test -ef`), since zsh's `pwd -P` there prints the directory it was in before, and otherwise as given;
  started in `/` it refuses whatever `HOME` is, unset, empty or `/` included, with a message naming the root rather than a home;
  with `TMPDIR` unset, empty, or not a directory it can write (macOS sets it to the per-user one a sandbox can deny),
  it runs uv alone with `TMPDIR=/tmp` when `/tmp` is writable,
  and the Python it starts inherits the environment unchanged.
  Hard lines, never crossed even with approval: never write the vetted-ops
  policy (except the framework's own grants for declared callers, through
  `vetted-op-grant add` behind its prompt); never edit a committed file (`.claude/settings.json`, `.gitignore`,
  `.apache-magpie.lock`, `.apache-magpie-overrides/**`; `add` may change a
  committed policy in the working tree, which the user commits); never weaken a deny
  rule or remove a sandbox restriction; never read credential files.
  It never commits and never runs `adopt`/`unadopt`; staging committed
  files happens only inside the `setup update` flow of phase 1.
  Stamps: its own `upgraded` block, plus the existing skills' stamps through
  their own commands; it records `"isolated_setup": {"enabled": false}` in the
  personal layer's `reconciled.json` when the user declines the isolated setup.
  On a non-Claude harness every `[bypass]` item becomes a *Run these yourself*
  command.
  The sandbox write scope is gathered, not assumed: a sandboxed probe write in
  each directory a plan item would write to (the nearest existing parent for
  one not created yet), and a write outside that scope carries `[bypass]`
  (#1816, #1817).
  A user-scope script copy is refreshed only from the installed
  `magpie-security-tools` plugin (`~/.claude/magpie/security-tools/agent-isolation/<file>`,
  written with `install -m 0755`) or from a framework checkout through
  `verified-copy.sh` as the plugin ships it, never the checkout's own copy;
  with no plugin link the copy goes under *Run these yourself* (#2728).
  The helper fetches upstream `main` into a new, empty repository with the
  global and system git config ignored (`GIT_CONFIG_GLOBAL=/dev/null`,
  `GIT_CONFIG_NOSYSTEM=1`, no template), refuses a modified, untracked or
  ignored file or one that differs from that `main`, reads nothing from the
  checkout's own repository, and writes the copy from the fetched blobs;
  `--check` reports without copying (#2728, #2730).
  A copy that differs from its framework source is first looked up by SHA-256
  in `tools/agent-isolation/shipped-hashes.json` (shipped in the plugin too),
  which lists each inventoried source's hash at every final release tag:
  a listed hash is an older shipped version (#2731).
  Otherwise it is told
  apart by its `git hash-object` blob: found in the framework's full history
  it is a stale shipped version (*Update*, or *Fix* for a security fix); not
  found, it carries local edits and goes under *Still open* with its diff.
  With neither a manifest match nor full history, the copy becomes an item ending
  `(replaces N lines only this copy has)` whose bypassed call backs the old
  copy up first.
  A script entry that is not a plain-content copy is routed to the
  `setup-isolated-setup-install` step that installs it (K, P.3, L, M, or the
  agent-guard wiring of P).
  `setup update` ends by pointing at it, or hands back to it when it started the run.
  Skill names here are the marketplace form.
- Docs: `docs/setup/` (install recipes, agentic-overrides contract,
  prerequisites, `commit-attribution.md`).
  `docs/setup/uninstall.md` states that uninstall preserves the personal
  layer and gives the manual removal for each home
  (`rm -rf "$(git rev-parse --git-common-dir)/apache-magpie"` when only
  installed, `.apache-magpie-local/` per checkout when adopted).
- Commit attribution: `commit-attribution.toml`, committed in
  `.apache-magpie-overrides/` (project policy) and in the personal layer
  (a contributor's preference), scaffolded from
  `plugins/magpie-setup/templates/commit-attribution.toml` (#1385).
- Lock files: `.apache-magpie.lock` (committed — a pin on the snapshot
  methods, a floor on `method: marketplace`) and
  `.apache-magpie.local.lock` (gitignored, what this machine fetched).
  The lock also carries a generated `reconciled:` block — version, date,
  and a per-skill `surface_hash` map — once anything has been configured or
  adopted; the identical shape lives in the personal layer's
  `reconciled.json` (`<git-common-dir>/apache-magpie/`) for a
  configured-but-unadopted project.

## Behaviour & contract

- **Active harness.** `setup-detect-harness` returns a JSON object with `harness` and `source`.
  Resolve it from local session markers without writing state, even on first use.
  Prefer a supported ID from a session marker (`session`) over a hint (`hint`).
  With `--require-session`, a hint yields `{"harness":"unknown","source":"hint"}`.
  Return `unknown` with source `absent` for no signal or `unsupported` for an unrecognized signal.
  Conflicting supported IDs at the highest matching tier yield `unknown` with source `ambiguous`.
  Only then include `candidates`, a sorted list of the distinct supported IDs at that tier.
  Never expose raw marker values.
  With `--project-root`, also return `recognized_harnesses` (runtime IDs including hint-only matches) and
  `registered_targets` (a map from target IDs to project-relative skill directories wired to the setup bootstrap or detector).
  Keep both fields even for an unknown runtime.
  Shared snapshot links record registration without verifying the external destination.
  Return `{}` for no registrations and `null` for an inaccessible project.
  Validate a previous result with `--validate-result STATUS` and its unmodified stdout on stdin, keeping the original report mode.
  Reject missing, extra or duplicate fields and invalid value combinations.
  Target paths must match the registry.
  A failed helper or malformed response yields only `{"harness":"unknown","source":"invalid"}`.
  Never infer a default from registrations, the model, installed software or documentation.
  Shared skill prompts can route by this ID without naming a vendor or encoding its detection rules.
- **Marketplace first.** `setup install` with no `method:` proposes the
  marketplace install and prints the running agent's exact commands; it
  proposes the snapshot only for a stated reason (no plugin mechanism,
  signed artefact, committed pin, or the framework checkout itself). Both
  installs live on one machine at once is a supported *repo* state but a
  double-load for that machine — the skill surfaces it rather than stacking
  them silently.
- **One committed skill, no submodules, no vendored framework copies.**
  The snapshot lives in a gitignored `.apache-magpie/`.
  The one committed skill, `magpie-setup`, is copied out of it as real files (`cp -RL`):
  `skills/setup` is a symlink there, and a copied link would point at nothing (#3239).
- **`.agents/skills/` is the canonical home** for framework-skill
  symlinks (the path shared by Codex, Cursor, Antigravity, Copilot, Pi, Goose, …);
  every other agent dir (`.claude/skills/`, `.github/skills/`, holdouts)
  gets per-skill relay symlinks into it. This is uniform — there is no
  per-project skills-dir convention to detect.
  Grok is a native relay target (`.grok/skills/`, #1488), not a reader of
  the canonical path: it reads `.agents/skills/` only at user scope.
  It also reads Claude Code skills, so `.claude/skills/` relays reach it too.
- **Committed lock is the source of truth.** A fresh contributor runs
  `/magpie-setup` and re-installs to the project's pinned version on the
  snapshot methods, or is brought up to its floor on `method: marketplace`.
- **Drift detection** at the top of every framework skill: if the
  gitignored local lock has drifted from the committed pin, the skill
  proposes `/magpie-setup:setup update`.
  The check is the shared pre-flight block's `setup_preflight` run (see
  criteria 4 and 24); skills carry no `## Snapshot drift` section of their
  own (removed in #1470).
  The block's commands use the Claude Code marketplace spelling and say how to name them elsewhere: `/magpie-setup <arg>` on a pinned-snapshot or self-adopted install, `$magpie-setup <arg>` on Codex, and upgrade as its own skill (`magpie-setup-upgrade`, `$magpie-setup-upgrade` on Codex), never an argument to setup.
  When the runtime or installed name is unknown, the agent names the skill and asks rather than printing a command that may not exist (#2785).
- **Session-start drift banner (Claude Code).** The `magpie-setup` plugin
  ships a Claude Code mod, `plugins/magpie-setup/hooks/drift-check.ts`
  (registered in `hooks/hooks.json`, #1552), that reads the committed lock
  at session start, spends no model tokens, and shows a warning above the
  prompt naming `/magpie-setup update` when it finds drift.
  On `method: marketplace` it applies floor semantics: drift only when the
  installed plugin version is below `min_version` (PEP 440, dev segment
  included).
  On `git-tag` / `git-branch` it compares the pin's `ref` / `commit` with
  `.apache-magpie.local.lock`'s `source_ref` / `fetched_commit`; on
  `svn-zip` it compares `ref` with `source_ref`; a missing, empty or
  malformed lock of either kind is reported as drift.
  `update`, `verify` and a re-install also resolve a `git-tag` pin
  upstream and compare it with the committed `commit` anchor: a moved
  tag stops them with both commits named, as `skill-sources` does for a
  trusted source; only a deliberate `bump-committed` re-pins.
  A trusted source is fetched beside its live snapshot and swapped in only
  when the check passes; after a failed check the live snapshot stays only
  when the local lock records it as fetched and verified, and is unlinked
  and removed otherwise.
  `method: local` is adopted with no drift (#1614), and a repo with no lock
  shows nothing.
  Any error is a silent no-op; the `check-upgrade.sh` command hook stays
  wired beside it for sessions where mods do not load.
- **The committed lock is not written by hand (Claude Code).**
  `drift-check.ts` registers `tool.call` guards on Write and Edit, with `plugins/magpie-setup/hooks/lock-write-guard.ts`, that deny a direct write of an existing `.apache-magpie.lock` (#2810).
  The setup steps that rewrite it are reconcile, adopt Step 2 on a re-adoption, and update's opt-in family recording and `bump-committed`.
  Each creates `.apache-magpie-local/setup-write-ok` before the write and removes it afterwards; the guard ignores a marker older than ten minutes.
  Creating a lock that does not yet exist, and `.apache-magpie.local.lock`, are not guarded.
- **Dangerous-permissions system message (Claude Code, mods or not).**
  `plugins/magpie-setup/hooks/permission-mode-warn.sh`, a settings hook
  wired in `hooks.json` on `SessionStart` (no matcher) and
  `UserPromptSubmit`, prints a `systemMessage` starting
  `!!! PERMISSIONS SKIPPED` whenever its input's `permission_mode` is
  `bypassPermissions`, and nothing for any other mode. An event that
  carries no `permission_mode` (`SessionStart` does not) is judged by the
  launch flag instead: `--dangerously-skip-permissions` or
  `--permission-mode bypassPermissions` on an ancestor process's command
  line, read with `ps` (the hook runs outside the Bash sandbox). It is the
  warning of record: a built-in hooks module can consume the `classic.*`
  events before any user-tier mod sees them, and no mod render surface
  carries the mode, but the settings hooks beneath still run. Warn-only,
  `/bin/bash -p`, a fixed `PATH`, stdin and `ps` only.
- **Dangerous-permissions warning band (Claude Code mods).** The mod does
  not watch the live mode (no signal reaches it reliably). Its hooks live
  in `drift-check.ts` (a plugin loads one hooks module and takes one hook
  per event, and the oldest supported Claude Code follows `$` only into
  functions of the module file itself), and the pure decisions in
  `plugins/magpie-setup/hooks/permission-warning.ts`.
  At session start it draws a red warning above the prompt, ahead of any
  drift notice, with no dismiss button, and toasts it, for
  `permissions.defaultMode: bypassPermissions` unless
  `disableBypassPermissionsMode` is `disable`, and toasts a note for
  `skipDangerousModePermissionPrompt`.
  A Bash call with `dangerouslyDisableSandbox: true` gets a toast.
  It is observe-only: it never approves, denies or rewrites a call.
  Every warning points at the published `docs/quick-start/security.md`
  page (`https://magpie.apache.org/docs/quick-start/security`).
- **Skipped-permissions footer tag.** Where mods do not load, the
  `sandbox-status-line.sh` status line leads with a white-on-red
  `!!! PERMISSIONS SKIPPED !!!` ahead of the sandbox tag when the first
  `permissions.defaultMode` in its settings walk is `bypassPermissions`,
  or when an ancestor process's command line carries
  `--dangerously-skip-permissions` or `--permission-mode bypassPermissions`
  (the statusLine payload has no permission mode, and the status line runs
  outside the Bash sandbox, so `ps` can read it). A mode switched on
  in-session is not visible to it; the settings hook covers that.
  Its dirty check runs `git status` under a configuration the script writes, holding only the settings that decide how files and the index are read.
  It shows `?` instead of a clean tree when that check fails, or when the repository's own config names a filter command, `core.fsmonitor`, `core.hooksPath` or an include (#3384).
  It copies a setting only when its whole value is letters and digits, and reads a key with an empty value as false, as git does (#3501).
  The script takes its programs from fixed system and package-manager directories, and `magpie-python` from `~/.local/bin`, whatever `PATH` the session has; a missing program drops only its own segment (#3457).
- **The session-start command hook runs only code the sandbox cannot
  rewrite** (#1791, #1794).
  `check-upgrade.sh` prints `Apache Magpie updated (<old> -> <new>)` (or a
  first-activation line) naming `/magpie-setup:upgrade` when the
  installed version moves forward, once per version.
  It runs outside the sandbox, so nothing the session environment sets may
  choose what runs: `hooks.json` wires it as `/bin/bash -p <path>` (the
  shebang says the same), it sets a fixed system `PATH`, and it runs
  `setup_preflight` only under a root-owned Python 3.11+ from
  `/usr/bin`, `/usr/local/bin` or `/opt/homebrew/bin` whose every path
  component, symlink hop, standard library and neighbouring shared libraries
  are root-owned and not group- or world-writable, with no `pyvenv.cfg`.
  That interpreter runs under `env -i` with `-I -S`, so neither inherited
  variables, site-packages nor the opened project reach `sys.path`.
  With no such Python the hook prints its own notice alone, says when that
  leaves the uv cleanup below undone, and skips the isolated-setup warning,
  which only the pre-flight can decide.
  Tests: `tools/setup-preflight/tests/test_session_hook.py`.
- **Session start cleans up two stale sandbox settings**, adopted or not, and
  tells the user what it did.
  It removes a `~/.local/share/uv` write grant from the checkout's
  `.claude/settings.local.json` and reports one it could not remove or that
  sits elsewhere (#1788), and drops a repository-level `core.hooksPath`
  pointing at the repo's own `.git/hooks` when the whole-user git-hook
  dispatcher is installed, only reporting any other value (#1792).
- **A snapshot's source is checked before it is fetched or reused**
  (`setup_preflight.snapshot_source`): `install` and `update` stop for a
  confirmation when the committed lock's `url` is not the `apache/magpie`
  repository or its release area, and never use a snapshot the repository
  itself carries, or an existing one that is an `svn-zip` or lies outside a git repository. Before a floor command is
  proposed, the pre-flight likewise checks which repository the name
  `apache-magpie` is defined as.
- **An `svn-zip` lock may carry `sha512:`** (#1596), the released zip's
  digest `locks.md` documents; `setup_preflight` accepts it only on
  `method: svn-zip`, rejects it on any other method and reports an empty
  value as missing. It is not compared against the local lock, and other
  unknown keys still make the lock malformed.
- **Grok action guard** (#1516). With Grok as a selected runtime, a
  marketplace install uses the enabled `magpie-agent-guard` plugin's bundled
  hook and adds nothing to the repo.
  A framework checkout or pinned snapshot gets exactly one Magpie-owned
  project hook, `.grok/hooks/magpie-agent-guard.json`, derived from
  `plugins/magpie-setup/templates/grok-agent-guard-hook.json`, which starts
  the staged guard engine that `current` names for Grok, never the checkout's own, as `magpie-python -m agent_guard --grok`, and blocks
  with exit 2 when no copy is staged, the launcher is missing (#2488) or the engine exits with anything but 0 or 2 (#3106); a pinned snapshot uses
  the `grok` entry of `plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json` instead.
- **Staged guard engine on snapshot installs.** Every snapshot-install guard
  registration (the Claude Code `settings.local.json` hook, Codex, Copilot
  CLI, Grok) is an entry of `plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json`: it reads
  the snapshot's version from `.apache-magpie/pyproject.toml` and starts the
  read-only copy under
  `~/.local/share/apache-magpie/<harness>/agent-guard/<version>/`, never the
  snapshot's own engine, and blocks every shell command when that
  copy is missing. The operator stages it in their own terminal by running
  `tools/agent-guard/stage-engine.sh` from a fresh download of the pinned
  version (`docs/setup/staged-guard-engine.md`), which copies the engine and
  every plugin's skills (guards, `SKILL.md` and the Markdown the `--caller`
  check reads). `install` and `update` print that command before
  wiring or refreshing (update fetches the new snapshot into
  `.apache-magpie.next/`, and the operator stages the version read from its
  `pyproject.toml`, from the ref actually fetched, and swaps it in, in one
  command; the swap handles a missing old snapshot and a leftover
  `.apache-magpie.prev/`). Staging always replaces a copy of the same version,
  records its provenance in `STAGED`, and points the harness's user-scope
  `current` file at it, flipping every named harness only after all their
  copies are in place and putting a replaced copy back if the new one cannot
  move in; it leaves the agent-guard directory, its versions and `current`
  read-only; the hook loads only that version, and only while the
  snapshot is the same version, so the workspace cannot select an older
  staged copy; each
  failure path answers with the harness's own blocking form (Claude exit 2,
  Codex and Copilot a JSON deny, Grok a JSON deny with exit 2), and Codex and
  Copilot find the project root by walking up to `.apache-magpie/`, without
  git; `verify`, `setup-upgrade` and `setup-isolated-setup-update`
  report a missing or writable copy, a hook still loading the snapshot's
  engine, and copies of other versions. Plugin installs and the framework
  checkout keep their own registrations.
  `install`, `update` and `uninstall` touch only that file, surface a diff
  before replacing or removing a hand-edited copy, leave every other
  `.grok/hooks/*` file and `.grok/config.toml` alone, and never grant or
  reset Grok's project-hook trust, which stays the operator's decision.
  `verify` 8h.1 checks the wiring with `grok inspect --json`, warns on no
  guard or a duplicate one, and asks the operator for one allowed and one
  denied shell command as the live check.
- **Kiro guard without a snapshot.** The Kiro hook
  (`plugins/magpie-setup/templates/kiro-agent-guard-hook.json`, matcher
  `shell`) has no snapshot version to match, so it loads the copy that
  `~/.local/share/apache-magpie/kiro/agent-guard/current` names, staged by
  `tools/agent-guard/stage-engine.sh kiro` from a clone of the release tag or
  the SHA-512-verified source archive
  (`docs/setup/staged-guard-engine.md#kiro-without-a-snapshot`);
  `MAGPIE_AGENT_GUARD_SRC` overrides it; a missing launcher, no engine, or an
  engine exit other than 0 or 2 blocks with exit 2 (#3087).
- **Overrides are agent-readable Markdown** under
  `.apache-magpie-overrides/`, consulted at runtime and merged before
  default behaviour ([pairing/correctability is the model]).
- **Overrides are additive, never authority inversion.** An override may
  supply adopter-specific process details, paths, labels, or wording, but
  it must not replace or weaken the framework's safety, confidentiality,
  privacy, or external-content-as-data baseline. If an override conflicts
  with those baseline rules, the framework rule wins and the conflict is
  surfaced.
- **Personal overrides** live in the personal layer — `.apache-magpie-local/`
  when adopted, `<git-common-dir>/apache-magpie/` when not — a
  per-person sibling to the committed `.apache-magpie-overrides/` that is
  never committed. It is read at runtime under the same additive-only
  guardrail as any override: it may carry a person's paths, wording, or
  capability/MCP enablement (for example a release manager enabling a
  Policy MCP that other members leave off), but it cannot weaken the safety,
  confidentiality, or privacy baseline. Precedence, first hit wins:
  personal layer -> `.apache-magpie-overrides/` -> organization
  defaults -> framework default. Adoption scaffolds the overrides store and
  the `.gitignore` entry for `.apache-magpie-local/`; an unadopted
  project's personal layer is inside the git directory and needs none. This is the surface that makes hybrid
  setups work: one person can run Magpie against a shared or non-adopting
  repo without committing anything or requiring teammates to opt in.
- **Delegation to project skills.** An override file may carry a
  `delegate:` frontmatter block naming one of the project's own skills and a
  mode (`replace`, `merge` with a confirmed step list, `before`, `after`).
  `setup_preflight.delegation` resolves it along the same chain (first
  declaring layer wins, `delegate: off` opts a person out) and refuses a
  malformed block, a missing or out-of-repo skill, a Magpie skill as
  delegate, or a merge that skips a baseline step. The pre-flight reports
  `delegated`, `delegate-refused` and `handoff-delegates` (rules `step-13`):
  the Magpie skill stays the entry point and keeps confirmation gates,
  scrubs, external-content-as-data and the privacy-LLM gate around the
  delegate, and hand-offs name the delegate but invoke the Magpie skill.
  `setup delegate` (optional from `config` and `adopt`) scores project skills
  against Magpie's deterministically and writes a block only on a yes;
  `setup-override-upstream` never upstreams a delegate block.
- **One-shot default run.** A per-invocation switch runs a skill against
  framework defaults for that session only, ignoring both
  the personal layer and `.apache-magpie-overrides/`, without editing or
  removing either file. The safety baseline still applies.
- **Adoption records a floor, not a pin.** On the marketplace path,
  `adopt` writes `.apache-magpie.lock` with `method: marketplace`, through
  `setup-lock-write`, a `min_version` equal to the version installed at
  adopt time, and a plugin list seeded with the framework's four plus
  `magpie-security-tools` (#1787, #2833). Both are minimums:
  contributors may run newer versions and more plugins, and nothing is
  ever downgraded, removed, or pinned. The derived
  `extraKnownMarketplaces` entry is written untagged.
- **Some families are better kept personal.** `adopt` advises keeping
  `magpie-security` personal (every contributor would pay its always-on
  cost for one maintainer's work) and refuses `magpie-contributor-growth`
  by default (committed thresholds and nomination criteria become a public
  checklist contributors can point at to demand promotion). An explicit,
  quoted risk acceptance overrides the refusal and is recorded as a lock
  comment; the family's configuration still stays in the personal layer.
- **Adopting `magpie-repo-health` walks the hardening configuration once**
  (#3019).
  When Step 1 adds `magpie-repo-health` to the floor on this run, `adopt` runs its repo-health hardening step; when the lock already listed the family, it says so and re-asks nothing.
  An `apache/` remote, a root `.asf.yaml` or `organization: ASF` only proposes the ASF profile, which the maintainer confirms before `organization: ASF` is written.
  Otherwise the management model comes from `vetted-op-read --caller setup repo-viewer-permissions`, a caller granted only that read (#3066): `admin: true` is `self-admin`, anything else or a failed read is `delegated`, never the maintainer's word alone.
  It asks for the admin contact under `asf` and `delegated`, walks the catalogue's categories once for opt-outs (each with a required reason and an optional `until`), the check interval (default 28), and the cloud providers CI reaches, collecting only the identifiers of the `hardening.cloud` template, never a secret, and showing the single sign-on login steps of `docs/repo-health/cloud-login.md` for the maintainer to run in their own terminal.
  With a provider selected, it records `cloud.iac` (Terraform or OpenTofu, repository, layer directories, plan and apply environments) and, on a separate yes, scaffolds the provider's whole access and workload layers from the `hardening-apply` templates and its workflow to `.github/workflows/cloud.yml`, keeping only the chosen tool's version file (#3064).
  It writes the answers over the templates' default directories and environments in the workflow's `paths:`, `ACCESS_DIR`, `WORKLOAD_DIR` and `environment:` lines, and into a new access-layer `terraform.tfvars` (`github_repository`, `plan_environment`, `apply_environment`), and no other value (#3079).
  It never runs `terraform`, `tofu`, a cloud login, plan or apply.
  It edits the `hardening` block of `.apache-magpie-overrides/repo-health-config.md` in place, stages it only once `repo-health-config hardening` passes, then runs `repo-hardening-audit` once as the baseline and reports its counts in the recap.
  Skipping the step on re-adoption still stages Step 4b's own writes (#3065).
  Eval suite: `tools/skill-evals/evals/setup/adopt-repo-health/`.
- **The lock is harness-neutral; the wiring is not.** The lock is
  written on every client. `.claude/settings.json` is derived from it
  and written only where the harness can express it.
- **Committed floor, local rest.** The committed `.claude/settings.json`
  holds only what every contributor shares; personal settings, and the MCP
  tools of families installed on one machine but not adopted, live in
  `.claude/settings.local.json`. `setup update` reconciles that file (the
  framework checkout's template plus the registry) and hands the write to
  the user, adding missing entries and removing dropped ones only on
  confirmation.
- **A family enabled for the user but not adopted here is kept or hidden,
  once** (#2373). Under Claude Code, a `magpie-<family>@apache-magpie`
  enabled in the user-scope settings loads in every project; absence from a
  marketplace floor never means *disable*. The same reconcile step runs
  `magpie-python -P -m setup_preflight.local_families candidates` and asks, per
  family in `ask`, keep it here or hide it here with
  `"<plugin>@apache-magpie": false` in `.claude/settings.local.json`; a hide
  already made in another worktree is in `apply`, added without asking.
  Substrate plugins and any plugin a project settings file already names are
  never candidates. Answers are recorded with `local_families record` under
  `local_families.<plugin>` in `reconciled.json` (`keep` is never asked
  again, `disable` lists the worktrees it was applied in), in the checkout's
  own stamp and read merged. Once the floor adopts a hidden family, the step
  offers to remove the hide (`restore`), but only a `false` Magpie applied
  and recorded in that checkout's own stamp; a hide in the main checkout's
  settings seen from a worktree (`restore_in_main`) is restored from the
  main checkout. Inside a sandbox that denies the user-scope settings
  (`user-settings-unreadable`), the agent reads the file with the harness's
  file-read tool and passes back only `{"enabledPlugins": {…}}` on stdin
  (`--user-settings -`), never a copy of the file. Separately, the
  pre-flight's `family` finding `family-not-adopted` gives a one-time,
  non-blocking hint under Claude Code (recorded as `hinted`), silent where
  the sandbox hides the user-scope settings.
- **Every skill's pre-flight brings the machine up to the floor** and
  then stops for a restart, and does so without asking only when the
  lock's `url` is `apache/magpie`. `magpie-vetted-ops` counts as part of
  every marketplace floor even when an older lock omits it: the family
  skills run their forge operations through its dispatcher.
- **`magpie-vetted-ops` is always installed and never unticked**, like
  `magpie-setup`. Installing it grants nothing: the permission bypass for its
  read dispatcher is wired only by the isolated setup, and only where the
  sandbox is configured.
- **A missing vetted-ops policy never blocks a setup run.** During any
  `setup` sub-action it is reported as n/a and the run continues; no policy
  is written to get past it. Every other skill, and a policy that exists but
  fails to load, still stops.
- **An import caller's grants and labels are part of a clean reconcile.**
  `setup reconcile` check 3a and `setup config` compare each configured
  security issue-import caller's `[callers]` entry with the vetted-ops README's
  configuration example, whatever tracker backend is selected, and for GitHub
  imports check `[values] labels` against the labels each importer sets (#1749,
  #1982).
  A missing grant or label is a finding, proposed as a minimal diff the user
  saves; setup never writes the policy itself, and never creates a missing one.
  The exception is missing grants for callers an approved policy declares:
  they are one `vetted-op-grant add` command (taken from `vetted-op-grant plan
  --json`, after the example's backend conditions), which adds them and
  approves the result behind its own permission prompt; `setup-upgrade` offers
  it as an **Add** plan item, never `[bypass]`.
  A skill is stamped clean only after re-reading the saved policy proves the
  grants and labels are there; a declined, unapplied or unreadable one stays
  unresolved.
- **The isolated-setup warning is shown once per session, in adopted repos
  only.** `magpie-setup`'s `SessionStart` hook warns while the machine has no
  isolated setup (its stamp, or else the most specific explicit
  `sandbox.enabled` among the project's `settings.local.json`, the project's
  `settings.json` and the user's `settings.json`, as Claude Code resolves it,
  so a `/sandbox` toggle-off in the project's `settings.local.json` overrides
  a wider `true`; the home directory's `settings.local.json` is not loaded and
  does not count): optional for a trial, recommended for longer use, the
  consequences of running without it, and a warning against pointing skills
  at untrusted content. A project opts out with `isolation_warning: off` in
  the committed `.apache-magpie-overrides/project.md`, which `adopt` asks
  about; a personal layer cannot opt out.
- **`update` splits on adoption:** nothing repo-side when the project
  has not adopted; `min_version` raised — never lowered — and staged
  when it has.
- **An unrecognised sub-action is never guessed** (#1391). A first
  argument that names no sub-action and is not a flag prints an
  "Unknown setup sub-action" message with close-match suggestions (edit
  distance one or two, or a prefix; every candidate when several qualify)
  and the full sub-action list, then waits.
  It runs a suggested sub-action only after the user confirms it, and
  never falls back to `install`, because `update`, `reconcile` and
  `adopt` stage committed files. The old sub-action name `upgrade` is not
  treated as unknown: it runs the `setup-upgrade` skill instead.
- **Stacked PRs only with write access** (#1430). The agent conventions
  block `install` writes into an adopter's `AGENTS.md`, like this repo's own
  `AGENTS.md`, tells agents how to open a series of dependent PRs.
  With push access to `<upstream>` (`gh api repos/<upstream> --jq
  .permissions.push`), every branch is pushed to `<upstream>` itself, each PR
  is opened in the browser from its approved body against the previous
  branch, and the stack is joined with `gh stack link`; the agent only
  suggests installing the `github/gh-stack` extension, never installs it.
  Without push access, the PRs go from the fork against the default branch
  with a *"Depends on #N"* line.
  `gh stack submit --auto` and letting `gh stack` generate titles or bodies
  are never used.
- **`AGENTS.md` only, never `CLAUDE.md`.** `install` never creates a
  `CLAUDE.md` or a `CLAUDE.md` → `AGENTS.md` symlink: Claude Code reads
  `AGENTS.md` natively in every session from 2.1.281, and a `CLAUDE.md` in
  the working directory or above makes it read `CLAUDE.md` files only. A root
  `CLAUDE.md` that only points at `AGENTS.md` is proposed for removal in the
  same commit; one with content of its own is left, and the user is told it
  shadows `AGENTS.md`. (2.1.277 still read `CLAUDE.md` only on a
  third-party provider or with telemetry off, and 2.1.277–2.1.280 reject
  Magpie's hook modules.)
- **The committed default set recommends, it does not install.** Claude Code
  2.1.349 and later does not load a plugin that only the project's
  `enabledPlugins` names until the contributor installs it, so on a fresh
  clone no Magpie skill runs and `magpie-agent-guard` checks nothing.
  `adopt`'s report prints the per-clone commands (`claude plugin install
  <plugin>@apache-magpie --scope project` for each floor plugin, then a new session or `/reload-plugins`),
  suggests them for the project's contributing guide, and never says that no
  install step is needed. The secure setup's `claude-code` floor is 2.1.349,
  the first release with that behaviour; verify check 5 hard-fails below it.
- **Commit attribution is a project choice** (#1385). `adopt` always asks
  the maintainer for the convention (`generated-by`, the default and the
  ASF convention; `assisted-by`; `co-authored-by`; `none`;
  `contributor-choice`; or custom wording) and writes it to
  `.apache-magpie-overrides/commit-attribution.toml`.
  `config` asks a contributor only when the project's file is absent or
  says `contributor-choice`, and writes
  `commit-attribution.toml` in the personal layer.
  This is the one configuration file where the project wins over the
  contributor's local copy; an unreadable file or unknown value fails
  closed to `generated-by`.
  Every skill that commits adds the trailer as a `--trailer` argument,
  never inside the message, so it stays visible to command-line guards.
  The framework repository pins `generated-by` for itself.
- **Adversarial reviewers are configured on request** (#1371).
  `config adversarial-review` (Step 3c, run only when named and only with
  the `magpie-adversarial-review` plugin installed) runs
  `adversarial-review detect`, pre-selects every available backend except
  the running harness's own model, writes
  `adversarial-review.md` in the personal layer from its template, and
  offers the Codex command file under the user's home directory,
  never inside a repository.
  `verify` check 8i reports configured reviewers whose CLI is gone and
  stale command files; `adopt` always flags `adversarial-review.md` as
  personal.
- **`method: local` has nothing to drift** (#1414). The framework
  checkout's self-adoption writes `method: local` with a `source:` key; the
  checker's lock parser accepts that key and returns no project findings
  for the method, and `update` on it only refreshes the pre-flight
  checker from the in-repo package and stops.
  Each canonical `.agents/skills/magpie-<n>` link of a self-adopted checkout
  targets the skill's real directory, `../../plugins/<family>/skills/<alias>`
  (`<alias>` is the frontmatter `name:`), derived from the `skills/<n>`
  symlink, never `../../skills/<n>`, a symlink chain the release archive
  refuses; `symlink-lint` enforces it, and `verify` and `install` describe
  the same target (#1781).
- **Every skill's pre-flight also compares its own generated
  `surface_hash` against the reconciliation stamp**, silently when they
  match, at no extra cost inside a sandboxed session: both values are
  already in context or in a file the pre-flight has already opened.
  A mismatch, a missing entry, or no stamp at all each propose a specific
  fix rather than a generic "something changed" — see the acceptance
  bullets above for the shape of each case. This check runs on every
  install method and does not read the marketplace plugin cache. It
  runs unless there is nothing to reconcile or the floor check is
  stopping the session for a restart — see acceptance criterion 17.

## Out of scope

- The runtime behaviour of the modes themselves.
- Editing the adopter's `.claude/settings.json` beyond what the install
  recipe declares.

## Acceptance criteria

1. A fresh `setup install` proposes the marketplace path first, names the
   agent's commands, and reaches the snapshot flow only with a stated reason.
2. Adoption commits only the bootstrap skill + lock/override scaffold.
3. The committed lock re-installs the same version on a fresh clone on the
   snapshot methods, and on `method: marketplace` brings a fresh clone up to
   the recorded floor, once `magpie-setup` or another family is installed on
   the machine, without capping it there.
4. Drift between local and committed locks is surfaced with a remedy that
   fits it: a missing local lock proposes `/magpie-setup:setup`; a differing
   `ref` or `commit` proposes `/magpie-setup-upgrade`, which runs `setup update`; a differing `method`
   or `url` (the machine fetched the framework another way, or from
   another source) proposes a full re-install with `/magpie-setup:setup`,
   because an upgrade cannot fix it. `setup_preflight` compares all four
   keys (`method` and `url` since #1435), and its `step-2` rules section
   carries the three remedies.
   Each committed key is compared with the local lock's own key for it:
   `source_method`, `source_url`, `source_ref`, `fetched_commit` (#1491).
5. Override files can be discovered and surfaced to skills without
   editing upstream skill bodies, and override text cannot weaken the
   safety/confidentiality baseline.
6. The personal layer is read as a per-person override
   surface that layers above `.apache-magpie-overrides/` (personal-local ->
   committed -> organization -> framework default, first hit wins), under the
   same additive-only guardrail, and works on a repo that has not adopted
   Magpie with nothing in its working tree (`<git-common-dir>/apache-magpie/`).
   A linked worktree of an adopted repo falls back to its main checkout's
   `.apache-magpie-local/`, per file.
7. A one-shot switch runs a skill against framework defaults for a single
   session, ignoring both override surfaces without deleting them, and the
   safety baseline still applies.
8. `adopt` on a marketplace install writes a `method: marketplace` lock
   carrying the installed version and the seeded floor, stages it, and
   commits nothing; the derived marketplace entry carries no version tag.
   It leaves `magpie-contributor-growth` out of the floor unless the
   maintainer explicitly accepts the stated gaming risk, which it records
   as a lock comment, and never writes that family's configuration files
   to `.apache-magpie-overrides/`.
9. A pre-flight on a machine at or ahead of the floor prints nothing; one
   below it installs or updates only floor plugins, reports what ran, and
   stops for a restart without removing, downgrading or pinning anything.
   The installed versions come from the running harness's own listing
   (`claude plugin list --json`, `codex plugin list --json`,
   `agy plugin list --json`, where the one `magpie` plugin carries the floor),
   the harness detected from its environment markers innermost-first, and the
   below-floor finding names that harness (`facts.harness`) and its commands;
   a harness with no listing command (Copilot CLI) or a listing that cannot be
   produced leaves the floor
   unknown (#1673; eval cases `preflight-floor` 16–18).
10. A pre-flight whose lock names a `url` other than `apache/magpie` runs
    nothing and asks first.
11. Version comparison is PEP 440: `0.10.0` satisfies a `0.9.0` floor, and
    `0.2.0` satisfies a `0.2.0.dev202609110041` floor.
12. `update` writes nothing to the repo when the project has not adopted,
    and raises — never lowers — `min_version` when it has.
13. `verify` reports a missing lock and an ahead-of-floor machine as not
    faults, and a shortfall as one.
14. `unadopt` removes the lock; `uninstall` leaves it; each says which.
    Neither removes the personal layer; removing it is a documented manual
    step (`docs/setup/uninstall.md` § Your personal configuration).
15. Every shipped skill carries a generated `surface_hash:` fingerprint
    covering its `requires_config:` list and the structural anchors in its
    `SKILL.md` and every sibling `*.md` detail file in its own directory
    (never a subdirectory), each anchor tagged with its source file; the
    field is written only by `tools/dev/skill-surface-hash.py --fix`. The
    generated pre-flight region inside `SKILL.md` and the generated
    `preflight-detail.md` sidecar beside it are both excluded: they are
    identical in every skill that carries them, so hashing either would
    move all 65 digests on any edit to the shared text and tell every
    adopter their configuration went stale when nothing about their skill
    changed.
16. The reconciliation stamp applies to every adopted or configured
    project regardless of install method: an adopted project's stamp is
    the committed lock's `reconciled:` block; a configured-but-unadopted
    project's identical stamp is its personal layer's `reconciled.json`; a
    project with neither has no stamp and the pre-flight check is silent.
    A skill named in both stores at once is an expected transitional
    state — `config` on one machine, `adopt` on another — reported by
    `reconcile`/`verify` with the local entry winning, and offered for
    cleanup by `reconcile`.
    Inside an adopted project the split is per skill (#2082): a skill only
    the personal layer configures (a personal override, or a
    `requires_config` file that exists only there) is stamped in the
    personal layer's `reconciled.json` `skills` map, never in the
    committed lock, and that personal entry is not a both-stores
    collision.
    The pre-flight (`setup_preflight/core.py` `_merged_personal_map`)
    merges the `skills` and `acknowledged.skills` maps of every personal
    layer, a linked worktree's own first, and skips an unreadable or
    undecodable `reconciled.json` instead of failing the verdict.
17. A skill whose current hash differs from its stamped entry names
    whether a `requires_config` entry stopped resolving or a structural
    anchor moved, and proposes `/magpie-setup:setup config` or a re-anchor
    accordingly. The one-time `/magpie-setup:setup reconcile` sweep is
    proposed only when **no `reconciled:` block exists in either
    store**; a block that exists but does not name this skill is
    silent, because the project does not configure this skill and the
    `requires_config` step already covers the case where it does.
    This check itself runs
    unless there is nothing to reconcile, or the floor check (criteria
    9–10) is stopping the session for a restart — a plugin installed or
    updated, commands only printed for lack of a CLI, or nothing run
    because of an untrusted marketplace `url` — in which case it is
    skipped rather than stacking a reconciliation proposal onto a
    restart notice; an *unreadable* plugin manager is not such a stop
    and does not prevent this check from running.
18. A per-skill finding the always-on pre-flight check shows is recorded
    (`acknowledged.skills`) the moment it is shown and does not repeat
    until that skill's hash moves again; a project-wide sweep declined
    outright is recorded (`acknowledged.sweep`) against the version the
    stamp itself records — the installed plugin version on a
    marketplace install, the framework version otherwise — and does not
    repeat until that version changes. `/magpie-setup:setup update` records
    no decline at all.
19. `/magpie-setup:setup reconcile` walks every skill an override file names
    **or** whose `requires_config:` entries resolve from the project's
    own config directories, resolves anchors and `requires_config`
    entries, reports sandboxed-session `unchecked` skills rather than
    claiming them clean, offers to drop a redundant local `skills`
    entry when both stores name the same skill, and — on confirmation —
    writes the stamp; a project with no adoption or configuration
    evidence at all reports nothing to reconcile and stops.
    An import skill is not stamped clean while its vetted-ops caller grants
    or required labels are missing or unverified.
    It looks an override file up by the skill's override name — the
    filename its *Adopter overrides* block names, the mapping
    `setup_preflight.delegation.override_name()` applies
    (`release-verify-rc.md` for `verify-rc`) — in both layers, never by
    the frontmatter `name:` (#2081); `adopt` Step 4d scopes the committed
    stamp the same way.
    Each in-scope skill is classed as committed scope (a committed
    override, or a `requires_config` file that exists in
    `.apache-magpie-overrides/`, so a personal copy shadowing it does not
    change the class) or personal-only scope; the class decides only
    where its stamp is written, and the personal `skills` map is updated
    in place, never rebuilt from one run, so an `unchecked` skill keeps
    its previous entry.
    A `requires_config` gap can be declined permanently: the skill goes
    into the personal layer's `reconciled.json` `declined.skills` list
    (hash-independent, never committed), and later sweeps auto-skip those
    gaps on one report line while still resolving the skill's override
    anchors; a personal override file for the skill cancels the skip
    (#2082).
20. `/magpie-setup:setup update` reconciles the overrides its walk covers and
    writes the stamp only for one that passes the target-skill, anchor,
    and `requires_config` checks — an override with an unresolved
    `requires_config` entry is left out rather than stamped clean.
21. `/magpie-setup:setup config` never writes a `skills` entry into the
    committed lock; on an adopted project it writes only
    `acknowledged.skills`, and only for a skill whose missing
    configuration that run actually wrote. `/magpie-setup:setup adopt` migrates
    the committed-scope entries of an existing local stamp's `skills` map
    into the lock and leaves the always-local keys (`verified_at`,
    `verify_suggested_at`, `acknowledged`, `declined`) and any
    personal-only `skills` entries behind in the local file;
    `/magpie-setup:setup unadopt`
    migrates `version`/`at`/`skills` back into the local file, merged with
    the personal-only entries and `declined`, before
    removing the lock, so the stamp is not stranded with it.
22. `/magpie-setup:setup verify` runs the reconciliation sweep read-only and is
    the only surface that compares installed plugin versions against the
    marketplace clone — dev segment included — reporting an unreadable
    clone as "could not check", never as "up to date"; the shared
    pre-flight block performs neither comparison. `setup.verify_interval_days`
    (project → organization → framework, default 14, `0` disables) gates
    how often the pre-flight block's last step suggests running it.
23. The shared pre-flight block is propagated into every non-exempt
    `SKILL.md` by `tools/dev/check-shared-blocks.py`, and a skill of an
    exempt family carries none; the generator removes a stale one.
    The `## Adopter overrides` section is likewise one declared block
    (`tools/dev/blocks/adopter-overrides.md`) in every skill that carries the
    section; the generator fills `{override_name}` per skill with the name of
    the `skills/<name>` entry that points at it, and a skill no entry points at
    is a hard error, never a silent skip.
24. The block runs `tools/setup-preflight` as a single command and acts
    only on its verdict. `{"verdict": "ok"}` is silent. An `action`
    verdict carries, alongside each finding, the text of the rules
    section that finding names, and the skill acts on a finding only
    through those rules — there is no second file to read. The block
    decides nothing else and carries exactly one rule of its own — never
    run `/magpie-setup:setup adopt` unattended — because that one must bind
    whether or not anything else was read. A command that did not run is
    never read as a pass, and is not re-derived by hand.
25. `tools/setup-preflight` resolves the deterministic half in two scopes:
    **project** (lock, snapshot drift, marketplace floor), memoised
    against the inputs it depends on so later skills in a session do not
    recompute it, and **skill** (this skill's fingerprint against the
    stamp, its `requires_config:` entries). It applies the already-shown
    suppression of criterion 18 itself. It exits 0 whenever it reached a
    verdict, findings included; a non-zero exit means the check could not
    run. The rules prose ships with the tool as one copy and is emitted
    per finding, so it cannot drift from the logic that selects it, and
    a finding naming a section that does not ship is an error rather
    than a rule-less instruction to act. Criteria 9, 10, 16, 17 and 18
    are enforced by its tests.
26. The checker is **copied into its `checker_dir`**
    (under the per-user `~/.cache/apache-magpie/preflight/`: the shared
    copy only from a known framework location (`layers.framework_roots`,
    resolved, never inside the project), the project's own
    `projects/<key>/` copy, with its `root-id`, from anything else — never inside
    a project) by `/magpie-setup:setup config` and refreshed
    there by `/magpie-setup:setup update`, because Bash can neither read nor
    execute the plugin cache under the framework's own recommended
    sandbox. The copy's source is the package inside the installed
    `magpie-setup` plugin on a marketplace install, and
    `<snapshot-dir>/tools/setup-preflight/src/setup_preflight/` (the same
    files, through the mirror link) on a snapshot install. `config` states that it installed an executable, since it may
    run unattended from a skill's pre-flight. `update` skips the refresh
    when no copy exists rather than creating one; it moves a copy an
    earlier version left in an adopted project's `.apache-magpie-local/`
    or in the project's `.git/apache-magpie/` or `.svn/apache-magpie/`.
    The refresh copies files from the `setup_preflight/` package beside the
    skill, never the `tools/setup-preflight/src` link (a plain `cp -R` of it
    leaves a dangling link), checks the new copy in a temporary directory with
    `--no-welcome`, and only then swaps it in, restoring the old copy if the
    swap fails; on a marketplace install the user runs it outside the sandbox,
    since the plugin cache is read-denied (#1722, #1747).
27. `tools/setup-preflight` also has a **machine** scope for the isolated
    (secure agent) setup, reported only where it is used here — an
    `isolated_setup` block in the personal layer's `reconciled.json`
    written by `setup-isolated-setup-install` / `-update`, or a project
    `.claude/settings*.json` that enables the sandbox — and silenced by
    `"isolated_setup": {"enabled": false}`. It proposes
    `setup-isolated-setup-update` once per change of the fingerprint of the
    files an install copies (`tools/agent-isolation/`,
    `tools/agent-guard/src/`, `tools/container-gateway/src/`, the dogfooded
    `.claude/settings.json`; documentation excluded), and otherwise every
    `isolated_setup_update_interval_days` (the personal layer's
    `project.md` → `.apache-magpie-overrides/project.md`,
    default 7, `0` disables the timer but not the change report). The
    fingerprint is computed on demand, never committed: from the checkout
    when it carries the framework source, else from a full framework copy
    a harness keeps under the home directory, never from anything the
    environment names; with none, the change report (pre-flight and
    `setup-upgrade` alike) is silent and the timer still applies.
    The stamp is written only by `magpie-python -P -m setup_preflight.isolated
    record-update | record-reminder`, never by hand; the proposal never
    runs the update and never blocks the skill.
28. The memoised project verdict is keyed on the lock files, the plugin
    listing, and the checker's own `core.py` and `lockfile.py`, so a
    checker refreshed by `update` never serves the previous code's
    answer (#1414). A `method: local` lock, `source:` key included,
    parses and yields no project findings.
29. An unrecognised `setup` sub-action is answered with close-match
    suggestions and the sub-action list, and nothing runs until the user
    confirms (#1391; eval suite
    `tools/skill-evals/evals/setup/step-unknown-subaction`).
30. `adopt` writes the project's commit-attribution convention to
    `.apache-magpie-overrides/commit-attribution.toml`; `config` writes a
    contributor's preference to the personal layer's
    `commit-attribution.toml` only when the project
    leaves the choice open. Resolution is project first, then contributor,
    then `generated-by`, failing closed to `generated-by` (#1385).
31. `setup config` scaffolds every template from
    `plugins/magpie-setup/templates/<file>` on a marketplace install and
    from `<snapshot-dir>/projects/_template/<file>` on a snapshot install;
    both are the same file (#1410).
32. In Claude Code, a session started in a repo whose lock has drifted shows
    the drift banner from the `drift-check.ts` mod with no model call; a
    marketplace install at or above its floor, a matching snapshot pin, a
    `method: local` lock and an unadopted repo show none (#1552, #1614).
    The mod passes `claude plugin validate --strict` and its
    `claude plugin test` suite.
33. An `svn-zip` lock carrying `sha512:` parses and yields the same project
    findings as one without it; `sha512:` on any other method, or with no
    value, makes the lock malformed (#1596).
34. Setup installs, upgrades and removes only
    `.grok/hooks/magpie-agent-guard.json` for a non-marketplace Grok
    runtime, adds no project hook when the `magpie-agent-guard` plugin is
    enabled, and never changes Grok's hook-trust state (#1516).
35. When a skill in scope reads or drafts mail (`security`,
    `release-management`), `setup config` proposes its mail backends:
    PonyMail and `apache-projects` selected by default for an ASF project,
    and `gmail-plaintext` (default) or the local Maildir backend for
    drafting, never the claude.ai Gmail connector. The drafting choice is
    per project (`mail_create` in `project.md`) with a per-person override
    (`tools.mail_create` in `user.md`, the one write outside the personal
    layer, made only after the user saw it). It hands every install over as a numbered
    *what to do next* list (`install.md` Steps 9c, 9d and 9e), including
    Thunderbird's *Repair Folder* for a draft that does not show up (eval
    suite `tools/skill-evals/evals/setup/step-config-mail`).
36. A `delegate:` block in a skill's override file routes that skill's work
    to a project skill: `setup_preflight.delegation` resolves it (no override,
    the four modes, personal over committed, malformed and baseline-skipping
    blocks refused whole — `tools/setup-preflight/tests/test_delegation.py`),
    the pre-flight's `step-13` rules keep the wrapper around the delegate,
    hand-offs name it and invoke the Magpie skill (eval suite
    `tools/skill-evals/evals/security-issue-sync/step-handoff-delegate`), and
    `setup delegate` proposes matches from a deterministic score and writes
    only on a yes (`test_discovery.py`, eval suite
    `tools/skill-evals/evals/setup/step-delegate-propose`).
37. `tools/setup-preflight` has a **family** scope: a `welcome` finding
    (rules section `welcome`, guide in `facts.guide`, its name in
    `facts.family`). `setup_preflight/guides/general.md` is due on the first
    run of any Magpie skill, and `guides/<family>.md` on the first run of a
    skill in that family; every one of the ten skill families ships a guide
    (`security`, `utilities` #1669, `contributor-growth` #1702,
    `pr-management` #1701, `pairing` #1706, `mentoring` #1708, `issue` #1709,
    `repo-health` #1724, `setup` #1725, `release-management` #1726), each
    linked from the family's README under `docs/`. The general guide's family list
    and every guide's shared footer (`guides/_footer.md`: the three choices and
    the `/magpie-setup:welcome-guide <family>` way back) are generated into the
    guide at `show` time, so a guide never names one that does not ship. At most one
    guide per run: a first showing beats a repeat, and between equals the
    general guide goes first, so a family guide first appears on the run
    after the general one. The skill's family is looked up in `families.py`, generated
    from frontmatter and kept current by `check-family-plugins`; the live
    scan also resolves a mirror entry checked out as a plain text file
    holding its target path, as git writes it without symlink support. The answer
    is recorded under `welcome.<guide>` in the personal layer's
    `reconciled.json` by `magpie-python -P -m setup_preflight.welcome record`, never
    by hand: `seen` shows again up to three recorded showings, `dismiss`
    until the framework version changes, `never` until
    `welcome enable` (the `setup-welcome-guide` skill). The guide never
    blocks the requested work, is skipped where there is no personal layer,
    and a layer holding only that record does not count as configured.
    Checker verification during `config` and `update` uses `--no-welcome`;
    unreadable optional guides do not suppress actual setup findings, and
    guide names cannot select Markdown files outside the shipped guides.
    The setup family runs no shared pre-flight, so the `setup` skill alone
    checks for its guide, before any sub-action:
    `magpie-python -P -m setup_preflight.welcome due --skill setup` answers
    `{"verdict": "ok"}` or the same `welcome` finding and rules the
    pre-flight would emit, built without importing `core`, and is silent
    when it cannot run; the other setup-family skills show no guide
    (#1829, eval suite `setup/welcome-first-run`).
38. A freshly scaffolded `project.md` carries `tracker.platform: TODO`, so
    `setup config` asks for the security-tracker backend (`github`,
    `jira` or `local-files`) on every first setup with a `security-*` skill
    in scope; the Jira steps map labels to whitespace-free names and
    require the backend's `doctor` to pass (#1683).
39. `setup config` Step 0 names the working copy's version control, as
    `layers.py` does (#1829): git keeps the personal layer in the git
    directory, a Subversion working copy (`.svn/` holding `wc.db` in the
    current directory) in `.svn/apache-magpie/`, and a directory with no
    version control in the in-tree `.apache-magpie-local/`. A `.svn/` only
    in a parent directory stops `config` and asks for it to be run from the
    working copy's root.
40. A VCS directory is the personal layer only when the current user owns it
    and it is the only one at the root; with both a `.git` and a Subversion
    working copy there, or a VCS directory another user owns, every copy of
    `unadopted_home` falls back to the in-tree `.apache-magpie-local/`.
    agent-guard runs its own git commands with `core.fsmonitor=false`, an
    empty `core.hooksPath`, `core.sshCommand=ssh`, only the https and ssh
    transports allowed, `submodule.recurse=false` and `GIT_NO_LAZY_FETCH=1`,
    so a crafted `.git/config` runs no program.
41. `setup_preflight.isolated` answers two questions apart (#2146):
    `installed` (the personal layer's stamp first, an explicit
    `enabled: false` meaning opted out; unstamped, any managed, main-worktree,
    project or user settings file that enables the sandbox) and
    `sandbox-active` (Claude Code's precedence walk, merged managed settings
    and their `managed-settings.d/` drop-ins first, the first explicit boolean
    winning, default false).
    `configured` remains as an alias of `installed`, so a contributor who
    toggles `/sandbox` off keeps the isolated-setup upgrade findings and the
    upgrade summary's state (`tools/setup-preflight/tests/test_isolated.py`).
42. When a `security`-family skill is in scope and `security_pages_url` is
    unset, `setup config` Step 3a.2 looks for the project's advisories page
    (for an ASF project `https://<project>.apache.org/security` and the site
    repository), then asks once whether one exists: a yes records the URL
    and offers advisory records; a no proposes creating one in the
    `cve-json-file` layout, drafted only on the user's go-ahead (#2219).
    Without a `security_pages_url`, `security-issue-sync` sends no
    security-pages reminder and the release-manager hand-off asks for no
    website edit.
43. Run from an adopter repository, `setup-upstream-fix` finishes Steps 1–3
    and hands Steps 4–5 over through the shared
    `handoff-to-another-checkout` block (also used by
    `setup-override-upstream` and `security-issue-fix`): to a live idle
    session in the user's framework clone (ListAgents / SendMessage in
    Claude Code, `codex queue` in Codex 0.149.0+; a busy session gets an
    offer of a sub-agent worktree or the other routes instead), to a sparse
    scratch clone inside this sandbox that excludes the harness's read-only
    paths and leaves it only as a `git bundle` the user fetches into a clone
    of their own (nothing runs in the scratch clone outside the sandbox), or
    to a brief file created private (umask 077, never overwritten) under
    `~/.cache/apache-magpie/handoff/` (never the session scratch directory)
    that the user opens a session on with a prompt naming no skill, after
    scrubbing it for public disclosure and showing it to the user (#2226;
    eval suites `tools/skill-evals/evals/setup-upstream-fix/step-0-preflight`
    and `tools/skill-evals/evals/security-issue-fix/step-4-handoff`;
    `tools/dev/tests/test_check_shared_blocks.py`).
    What the receiver does is per skill: for `setup-upstream-fix` it re-checks
    the Step 2 classification and the Step 3 duplicate search, then does
    Steps 4–5; for `setup-override-upstream` it does only Steps 5–6, skipping
    the adopter-only Step 0 checks; for `security-issue-fix`, on the
    `pull-request` flow only and whenever the clone is unset or unreachable
    whatever its `[git]` values, the brief is publication-neutral (desired
    behaviour, files, tests and neutral commit and PR text; no symptom,
    evidence, CVE, tracker, reporter or skill name), the receiver runs no
    security skill and opens a neutral PR, and the sender resumes at Step 10;
    on the Subversion flow an unreachable working copy still stops the run.
    The brief never hands over an action a permission rule or the user
    refused, and the receiving session shows its user the brief before
    acting on it.
44. `setup-isolated-setup-update`'s comdev MCP check resolves each server's
    directory from the `index.js` its registration names (user, per-project
    or `./.mcp.json`), prints only resolved paths, and skips a checkout
    whose origin is not `apache/comdev`, that is off `main`, or whose fetch
    failed; a refresh only fast-forwards to the checked `origin/main`,
    and the "run this again with --refresh" hint is printed only when at least one checkout is behind.
    When the sandbox hides the registration, the skill reads the `comdev_mcp`
    part of `vetted-op-read host-probes` first, which compares each checkout with
    `apache/comdev` `main` without a prompt (#3148). The operator runs the
    `comdev-mcp-check` tool (shipped in `magpie-security-tools`, run with
    `UV_CACHE_DIR="$HOME/.local/share/apache-magpie/comdev-mcp-check/uv-cache" uvx --from ~/.claude/magpie/security-tools/comdev-mcp-check`) in their own
    terminal only to refresh a checkout that `differs`, or when an older
    vetted-ops refuses `host-probes`; it reads only `~/.claude.json`
    (#2199, #2202, #2765;
    `tools/comdev-mcp-check/tests/test_comdev_mcp_check.py`).
45. In Claude Code, a session whose permission mode is `bypassPermissions`
    gets the `!!! PERMISSIONS SKIPPED` system message at session start and
    on every prompt, with or without mods (session start read from the
    launch flag), and any other mode gets none, even when the session was
    launched with the flag
    (`tools/setup-preflight/tests/test_permission_mode_warn.py`).
    With mods, a `permissions.defaultMode: bypassPermissions` setting also
    draws the red warning above the prompt, with no model call; a Bash call
    with `dangerouslyDisableSandbox: true` is toasted and passed on, never
    denied (`plugins/magpie-setup/hooks/permission-warning.test.ts`).
    The status line leads with `!!! PERMISSIONS SKIPPED !!!` under a
    `--dangerously-skip-permissions` ancestor or a `bypassPermissions`
    default mode, and shows none otherwise
    (`tools/agent-isolation/tests/test_sandbox_status_line.py`).
46. The security family recommends a plugin only for the security-model implementation
    the project names in `<project-config>/security-model.md`
    (`security_model.implementation`, personal layer first): `built-in`, the default
    when none is named, needs none, and every companion entry, Alpha-Omega's included
    (`tools/dev/companion-skills.json`, id `threat-model`), stays neutral.
    For a plugin-backed implementation (today `alpha-omega`), and for `model-prepare`,
    `model-verify`, `model-update`, `issue-triage` and `issue-invalidate` only, and only
    under Claude Code, the pre-flight reports
    `threat-model-missing`, `threat-model-stale` (installed version or commit differs
    from the local marketplace clone) or `threat-model-rubric-changed` (the model's
    §1.1 `Rubric` row names this implementation and pins another copy), rules section
    `threat-model-companion`.
    It reads files only; an absent plugin record counts as missing, an unreadable or
    malformed one means silence. It never installs, and
    `setup_preflight.threat_model_companion record-reminder` silences the same facts
    until they change (`tools/setup-preflight/tests/test_threat_model_companion.py`).

## Validation

```bash
test -f docs/setup/README.md
uv run --project tools/skill-and-tool-validator --group dev skill-and-tool-validate
```

## Known gaps

- **Marketplace distribution is a sibling surface**, specified separately in
  [`marketplace-distribution.md`](marketplace-distribution.md). It is the
  *default* way an adopter takes the framework; the snapshot install described
  here is the fallback. The skills delivered are the same tree either way —
  only the namespace of their invocation differs.
  <!-- gap-closes-when: none (narrative) -->

- **The `setup` welcome check is silent until the checker is in its
  `checker_dir` on a sandboxed marketplace install,** where the plugin cache cannot
  be executed, and on a machine whose installed checker predates the
  `due` action until `setup update` refreshes it.
  <!-- gap-closes-when: none (narrative) -->
- `stable`; gaps appear as new agent targets to add to the registry
  ([`agents.md`](../../../plugins/magpie-setup/skills/setup/agents.md)) or new override
  surfaces — recorded by the plan pass.
  <!-- gap-closes-when: none (narrative) -->
