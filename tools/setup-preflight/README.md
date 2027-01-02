<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [setup-preflight](#setup-preflight)
  - [Prerequisites](#prerequisites)
  - [Why it is installed into the project](#why-it-is-installed-into-the-project)
  - [Invocation](#invocation)
  - [Template scaffold](#template-scaffold)
  - [Derived wiring merge](#derived-wiring-merge)
  - [Per-user template](#per-user-template)
  - [Snapshot source check](#snapshot-source-check)
  - [Floor lock write](#floor-lock-write)
  - [Output](#output)
    - [The scopes](#the-scopes)
  - [Two rules that are the reason this is code](#two-rules-that-are-the-reason-this-is-code)
  - [Delegation](#delegation)
    - [Discovery](#discovery)
  - [Isolated-setup verification](#isolated-setup-verification)
  - [Repo-health state](#repo-health-state)
  - [Tests](#tests)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# setup-preflight

**Capability:** substrate:setup

**Harness:** agnostic

Resolve a project's Magpie setup state, and one skill's fingerprint,
into a machine-readable verdict.

Every framework skill has to answer the same question before it runs:
*is this project set up for the framework version now installed?* That
question used to be answered by prose the agent re-read on every
invocation of every skill. Most of it was not judgement at all — read a
lock, compare two hashes, order two versions, subtract two dates — so it
is answered here instead, once, deterministically, and testably.

What stays prose is what a model is actually for: which proposal to make,
how to word it, and the prohibitions. Those live in each skill's
`preflight-detail.md`, and a finding names the section that applies.

## Prerequisites

- **Runtime** — Python 3.14 via `magpie-python`. Standard library only,
  deliberately: the module is copied into the user's personal configuration
  layer and run with no project environment, where nothing else is available.
- **CLIs** — none required. The running harness's own listing command
  (detected from its environment markers, e.g. `claude plugin list
  --json` under Claude Code) is consulted when present; its absence or
  the absence of any harness marker is a supported state, not an error.
  `isolated_verify` also runs `git`, `claude --version`, and on Linux
  `bwrap --version` and `socat -V`, each optional.
- **Credentials / auth** — none.
- **Network** — none. Every input is a file in the project.
- **Optional** — `--plugin-list` accepts a listing the caller already
  read, so the tool never has to shell out.

## Why it is installed into the project

The obvious home is the plugin, and it does not work. Under the sandbox
the framework itself recommends, `~/.claude/plugins/cache/` is
read-denied, so a script shipped in the plugin can be read by the agent's
file tool but never *executed* by a shell — and a sandboxed marketplace
install is exactly the environment the reconciliation check was written
for. So `/magpie-setup:setup config` copies this module under the
per-user `~/.cache/apache-magpie/preflight/`, with or without version
control, and `/magpie-setup:setup update` refreshes that copy against the
framework version now installed. Where exactly depends on where the copy
comes from (`layers.checker_install_dir`):

- **From a known framework location** (`layers.framework_roots`, resolved,
  and never inside the project) — a harness's plugin install, or the framework copy
  under the user's home — it goes in the shared `checker_dir` itself and
  serves every project without a copy of its own. The last `config` or
  `update` from a plugin decides its version; it reads each project's own
  lock and configuration, so it serves projects pinned to different versions.
- **From anywhere else** — a pinned snapshot at `<project>/.apache-magpie/`,
  which a tarball can carry as easily as a real install, or any other
  directory, since the rule fails closed — it goes in `projects/<key>/`
  (`layers.project_checker_home`), where `<key>` is the first 16 hex digits
  of the SHA-256 of the project root's resolved path, and serves that
  project alone. Code from inside one tree never reaches the shared
  directory, so a crafted tree can run nothing in any other project.
  Symlinks are resolved on both sides before the comparison.
  Beside it, `root-id` records the resolved root's `st_dev` and `st_ino`
  (`layers.record_root_identity`): the path outlives the project, so the
  block and `layers.import_dir` use the copy only while the tree at that
  path is the one it was installed for, and otherwise fall back to the
  shared copy.

`uninstall` removes a project's own `projects/<key>/` copy with its
snapshot; it never touches the shared copy, which serves other projects.

**Pre-flight imports the checker only from outside the opened project.**
Every skill runs it as

```bash
PYTHONPATH="$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' "$HOME/.cache/apache-magpie/preflight" projects setup_preflight root-id)" \
  magpie-python -P -m setup_preflight …
```

The first `python3 -I` picks the directory — this project's own when it
holds a checker, else the shared one (`layers.import_dir`) — with the
standard library alone: `-I` keeps the working directory, `PYTHONPATH` and
the user site off `sys.path`, so choosing never runs project code. Then
`-P` (Python 3.11+) keeps the working directory off `sys.path` for the
checker itself, and no directory inside the project is on `PYTHONPATH` —
not the gitignored `.apache-magpie-local/` of an adopted project, which a
repository can still force-add, not the legacy in-tree one of an
unadopted project, and not the project's `.git/` or `.svn/` either. A git
commit cannot carry a `.git/`, but a Subversion checkout versions one like
any directory, and a tarball can carry a `.git/` or a `.svn/` (with its
`wc.db`) that `git` and `layers.py` accept as real. Otherwise a project
that shipped a `setup_preflight/` package would have its code run by every
skill's pre-flight before any confirmation, and opening it would be enough
to run its code. The personal *configuration* still lives where
`layers.py` says; only the executable lives outside every project.

The key is computed in the block rather than in a bootstrap module because
a bootstrap would itself have to live in the shared directory, which a
snapshot-only machine never fills; the one-liner needs nothing installed.

That has a consequence worth stating plainly: pre-flight may run `config`
unattended, so an unattended run can place an executable under the
user's `~/.cache/apache-magpie/preflight/`. It is framework code of the
same provenance as the framework the adopter installed, it is never
committed, and it is per-user — but it is a step beyond writing
configuration files.

## Invocation

```bash
PYTHONPATH="<checker_dir>" magpie-python -P -m setup_preflight \
    --skill magpie-pr-management-triage \
    --hash sha256:9f1c4e… \
    --requires pr-management-config.md
```

In the framework checkout, the same thing through the workspace:

```bash
uv run --directory tools/setup-preflight --project . setup-preflight --skill … --hash …
```

[`setup-detect-harness`](../../plugins/magpie-setup/skills/detect-harness/SKILL.md) also runs independently of pre-flight.

```bash
magpie-python -I <framework>/plugins/magpie-setup/skills/setup/setup_preflight/harness.py
```

The helper returns a routing result such as `{"harness":"codex","source":"session"}`.
Dedicated session markers take precedence over hints from agent names and inherited flags.
By default a recognized hint gives the harness ID with source `hint`.
With `--require-session`, a hint yields `{"harness":"unknown","source":"hint"}`.
No signal gives `unknown` with source `absent`, and an unrecognized signal gives `unknown` with source `unsupported`.
Conflicting supported IDs at the highest matching tier yield a report like `{"harness":"unknown","source":"ambiguous","candidates":["codex","pi"]}`.
Only ambiguous reports include `candidates`, sorted and deduplicated.
The helper never prints raw marker values.

To check a saved result, pass its exit status to `--validate-result` and its unmodified stdout on stdin.
Repeat `--project-root .` for a project report.
The validator checks the exact fields and their allowed combinations.
A nonzero exit, malformed report or input over 16 KiB yields `{"harness":"unknown","source":"invalid"}`.

Use `--project-root .` to include `recognized_harnesses` and `registered_targets`.
`recognized_harnesses` lists IDs the detector recognizes, including those identified only by hints.
`registered_targets` maps [target IDs](../../plugins/magpie-setup/skills/setup/agents.md) to project-relative skill directories wired to setup or the detector.
It is `{}` for no registrations and `null` if the project is inaccessible.
A shared target can serve several clients.
The plugin check generates the standalone helper’s target paths from that registry using the setup status collector.
For a shared snapshot the detector checks only the project links, never the external destination.
Registration says nothing about availability or the active session.

## Template scaffold

`setup install` Step 9 scaffolds `.apache-magpie-overrides/` from the shipped
project template. That copy is a named operation too:

```bash
uv run --project tools/setup-preflight setup-scaffold \
  --template <snapshot-dir>/projects/_template \
  --dest .apache-magpie-overrides --write
```

The copied checker runs the same command as a module:

```bash
PYTHONPATH="<checker-dir>" magpie-python -P -m setup_preflight.scaffold \
  --template <snapshot-dir>/projects/_template \
  --dest .apache-magpie-overrides --write
```

It copies the template's top-level files (a subdirectory such as `workflows/`
holds templates other skills render, not configuration), never overwrites a
file already present, and refuses a symlink in the template or at the
destination.
`.gitignore`, `pr-management-triage-ci-check-map.md`, the personal `user.md`
and the five personal contributor-growth files are excluded by default;
`--exclude` adds another.
Without `--write` it reports what it would copy and leaves the destination
alone. The report names the files it copied, skipped because they already
exist, and excluded, and any symlink it refused.

## Derived wiring merge

`setup adopt` Step 3 derives the marketplace entry, the `enabledPlugins`
entries and the MCP allows from `.apache-magpie.lock`, and merges them into
`.claude/settings.json` without touching anything else.
That merge runs here too, so the step is a named operation instead of code
the agent composes:

```bash
uv run --project tools/setup-preflight setup-settings-merge            # report only
uv run --project tools/setup-preflight setup-settings-merge --write    # apply
```

The copied checker runs the same command as a module:

```bash
PYTHONPATH="<checker-dir>" magpie-python -P -m setup_preflight.settings_merge
PYTHONPATH="<checker-dir>" magpie-python -P -m setup_preflight.settings_merge --write
```

`--settings`, `--lock` and `--registry` default to `.claude/settings.json`,
`.apache-magpie.lock` and the `family-mcp-allows.json` shipped inside this
package, so the default still resolves after `config` or `update` copies
`setup_preflight/` to the per-user checker directory.
The command adds the missing marketplace definition, the floor's missing
plugin entries (plus `magpie-vetted-ops@apache-magpie` when an older lock
omits it) and the derived `mcp__…` allows, in that order.
It never removes an entry and never rewrites an existing `apache-magpie`
marketplace definition, so a pinned one stays pinned.
The report lists both `plugins_added` and `allows_added`; when no MCP allows
are derived, it leaves an absent `permissions` block absent.
A write preserves an existing file's mode and non-ASCII values, and a merge
that adds nothing leaves the file byte for byte.
The report also names the marketplace the lock's `url` derives as
`marketplace_repo`. `url` is a security boundary, so any value other than
`apache/magpie` is refused until `--accept-marketplace` confirms it.
A file that does not parse, or a block of the wrong JSON type, is refused:
the command prints the `refuse` report, exits non-zero and leaves the file
alone.
A `plugins:` entry the `apache/magpie` marketplace does not ship is refused
too: the lock is a committed file anyone can edit, so the set of plugins the
merge may enable is closed.
Without `--write` nothing is written.

## Per-user template

`setup install` Step 9b places the per-user `user.md` template. That copy is
also a named operation:

```bash
uv run --project tools/setup-preflight setup-user-write \
  --template <snapshot-dir>/projects/_template/user.md \
  --dest ~/.config/apache-magpie/user.md --write
```

The copied checker runs the same command as a module:

```bash
PYTHONPATH="<checker-dir>" magpie-python -P -m setup_preflight.user_write \
  --template <snapshot-dir>/projects/_template/user.md \
  --dest ~/.config/apache-magpie/user.md --write
```

It never overwrites an existing `user.md`, refuses a symlink on either side,
creates the parent directory at `0700`, and writes the file at `0600`.
Without `--write` it reports and leaves the destination alone. The skill fills
the `TODO` fields after the copy; the command only places the template.

## Snapshot source check

`setup install` and `setup update` run this before they fetch what a committed
lock names, or reuse a snapshot that is already there:

```bash
uv run --project tools/setup-preflight setup-snapshot-source --project-root <repo-root>
```

It exits `0` for the `apache/magpie` repository or its release area on
`apache.org`, and `3` with one finding per thing to settle: another source, a
`ref` that is no branch, tag or version, a snapshot the repository itself
carries, or an existing one that cannot be checked (an unpacked zip, or any snapshot outside a git repository).
A lock that is missing or unreadable exits `2`. It fetches and writes nothing.
The copied checker runs it as `-m setup_preflight.snapshot_source`.

## Floor lock write

`setup adopt` Step 2 writes the marketplace floor in `.apache-magpie.lock`.
That write is a named operation too:

```bash
uv run --project tools/setup-preflight setup-lock-write --write \
  --lock <adopter-root>/.apache-magpie.lock \
  --min-version 0.3.0 \
  --plugin magpie-setup --plugin magpie-utilities \
  --plugin magpie-agent-guard --plugin magpie-vetted-ops \
  --plugin magpie-security-tools
```

The copied checker runs the same command as a module:

```bash
PYTHONPATH="<checker-dir>" magpie-python -P -m setup_preflight.lock_write --write \
  --min-version 0.3.0 \
  --plugin magpie-setup --plugin magpie-utilities \
  --plugin magpie-agent-guard --plugin magpie-vetted-ops \
  --plugin magpie-security-tools
```

It writes only the floor. It carries over the `reconciled:` block and the
comment lines above plugin entries, refuses to lower `min_version`, refuses a
plugin the `apache/magpie` marketplace does not ship, and refuses any other
marketplace until `--accept-marketplace` confirms it.
Without `--write` it reports the change and leaves the file alone.
The report names the action, the plugins, whether the reconciliation block was
preserved, which plugin comments were kept or dropped, and every other
comment line the new lock does not carry (`comment_lines_dropped`).
It also refuses a floor without `magpie-setup` and `magpie-vetted-ops`, or one
that lists a family needing `magpie-security-tools` without it.

## Output

```json
{ "verdict": "ok" }
```

…or a list of findings, each naming its scope and the
`preflight-detail.md` section whose rules apply:

```json
{
  "verdict": "action",
  "findings": [
    { "scope": "project", "code": "below-floor",       "section": "step-3", "facts": {…} },
    { "scope": "skill",   "code": "fingerprint-moved", "section": "step-4", "facts": {…} }
  ]
}
```

**Exit status is 0 whenever a verdict was reached**, findings included. A
finding is the answer, not a failure. A non-zero exit means the check
could not run, and the caller falls back to the detail file rather than
assuming the project is fine.

### The scopes

**`project`** findings are true of the checkout and identical for every
skill invoked in it — the lock, snapshot drift, the marketplace floor.
They are memoised in `<personal-layer>/.preflight-cache.json`, keyed
on the lock files' identity and the plugin listing and expiring after 15
minutes, so the second and later skills in a session pay only for their
own fingerprint comparison.

**`skill`** findings differ per skill: its fingerprint against the
reconciliation stamp, and whether its `requires_config:` entries resolve.

**`family`** findings are about the invoking skill as a Magpie skill and as a member of its family.
Today there is one: `welcome`, a first-run welcome guide, with its rules in the `welcome` section.
`setup_preflight/guides/general.md` is due on the first run of any Magpie skill,
and `guides/<family>.md` (today `security`) on the first run of a skill in that family.
At most one guide per run: a first showing beats a repeat, and between equals the general guide goes first,
so the family guide's first showing comes on the run after the general one.
`facts.family` names the guide (`general` or the family) and `facts.guide` carries it,
so the agent shows it without another read;
the general guide's list of family guides is generated from the files in `guides/`.
The family comes from `families.py`, a map of every skill's frontmatter `family:`
generated by `magpie-python -m setup_preflight.welcome write-constant`
and kept current by `check-family-plugins` (`--fix` regenerates it),
because a marketplace install's copy of this package has no skills to read.
The user's answer is recorded under `welcome.<guide>` (`welcome.general`, `welcome.security`) in the personal layer's `reconciled.json`:

| Choice | Shown again |
|---|---|
| `seen` (Continue, or no answer) | on the next run, three recorded showings in all |
| `dismiss` | after the framework version changes |
| `never` | after `enable` |

The version is the `magpie-setup` plugin's, read beside this package,
in the project's framework tree or in its pinned snapshot;
the personal-layer copy of a marketplace install has no manifest,
so there it is a fingerprint of this package, which `/magpie-setup:setup update` refreshes.
The finding is skipped where there is no personal layer to record into,
`--no-welcome` leaves it out, and a personal layer holding nothing but that record
does not make the project count as configured.

```bash
magpie-python -m setup_preflight.welcome list
magpie-python -m setup_preflight.welcome show   --family general [--color[=auto|always|never]]
magpie-python -m setup_preflight.welcome record --family security --choice seen|dismiss|never
magpie-python -m setup_preflight.welcome enable --family security
```

`show --color` renders the guide for a terminal, in colour only on a tty;
`--color=always` colours off a tty too (an agent's `!` shell command);
`NO_COLOR` turns colour off either way.
The [`welcome-guide`](../../plugins/magpie-setup/skills/welcome-guide/SKILL.md) skill
(`/magpie-setup:welcome-guide [<family>]`) is the user-facing way to run `show` and `enable`.

The other `family` finding is `family-not-adopted`, with its rules in the section of the same name.
It is due once, under Claude Code only, when the invoking skill's family is enabled in the user-scope Claude Code settings
(`~/.claude/settings.json`, or `$CLAUDE_CONFIG_DIR/settings.json`) as `magpie-<family>@apache-magpie`,
the project has adopted Magpie with a marketplace floor (`method: marketplace`) that lacks that family,
no project settings file names the plugin, and nothing is recorded for it yet.
`facts.plugin` names the plugin; the agent says so in one line and records `hinted`.
The hint is best-effort: inside a sandbox that denies the user-scope settings it stays silent,
and the reconcile step below is what asks.
The keep-or-hide question itself is asked by
[`setup update` → Reconcile the local agent settings](../../plugins/magpie-setup/skills/setup/update.md#reconcile-the-local-agent-settings),
which reads `candidates`:

```bash
magpie-python -m setup_preflight.local_families candidates --project-root <worktree> [--user-settings <file>|-]
magpie-python -m setup_preflight.local_families record --project-root <worktree> --plugin <plugin> --choice keep|disable|hinted|restored
```

`candidates` prints `ask` (no decision yet), `apply` (hidden in another worktree, not yet in this one),
`restore` (hidden here, adopted since: its local `false` would outrank the floor), `restore_in_main` (the same, hidden in the main checkout's settings)
and `main_checkout` (whether a hide here also reaches this checkout's linked worktrees, which load its settings first),
or `"applicable": false` with `reason` `not-adopted` (no marketplace floor),
`lock-unreadable`, `project-settings-unreadable` or `user-settings-unreadable`, each with the file's `path`.
For the user-scope file the caller reads `path` with its own file-read tool
and passes back only `{"enabledPlugins": {…}}` on stdin with `--user-settings -`, never a copy of the whole file;
a bare `enabledPlugins` object is refused.
A missing user-scope file is unknown too, since a sandbox can make it look missing (masked, or a symlink into a denied directory);
the caller's own read settles it.
Settings files are read as regular files only (non-blocking on POSIX), and undecodable bytes or a non-object `enabledPlugins` count as unreadable.
Only skill families from `families.py` are candidates, so a substrate plugin
(`magpie-agent-guard`, `magpie-vetted-ops`, `magpie-security-tools`) is never offered for hiding,
and neither is a plugin a project settings file already names.
Answers are kept under `local_families.<plugin>` in `reconciled.json`,
written to this checkout's own layer (`layers.stamp_dir`) and read merged across the personal layers, so a linked worktree also sees its main checkout's:
`keep` is never asked again, `disable` lists the worktrees it was applied in, and `hinted`, in any layer, never replaces either.
`record` refuses to rewrite a `reconciled.json` it cannot parse.
`restore` is offered only for a `false` Magpie applied: the file the effective entry comes from is a `settings.local.json`,
and a `disable` listing that checkout is recorded in **that checkout's own** stamp.
A record in a linked worktree's stamp, which its sandbox can write, never vouches for a `false` in the main checkout's settings.
`restore_files` names the file; `record --choice restored` closes the `disable` once the removal is copied.
`restore` lists only hides in this checkout's own settings: a hide in the main checkout's, seen from a linked worktree, is listed in `restore_in_main` (file in `restore_in_main_files`)
and restored by reconciling from the main checkout, so the `restored` record lands in the stamp that holds the `disable`.

Every `reconciled.json` reader merges the personal layers (`layers.merged_stamp`):
each top-level key, and each entry of a block (a welcome family, say), comes from the first layer holding it,
so a linked worktree's own stamp adds to its main checkout's instead of hiding it.
A block in `layers.WHOLE_BLOCKS` (`isolated_setup`, whose fields describe one state together) comes whole from the first layer holding it;
a worktree's first record of it starts from the block it inherits, and running the install or update skill there ends an inherited opt-out for that worktree only.
An unadopted repo's legacy in-tree stamp is never merged: it may have arrived with a clone, so it is read whole, and only when no other layer has a stamp file.
Writers add or replace only their own entries, in this checkout's own layer (`layers.stamp_dir`, which `setup_preflight.layers` prints, created on first write), never in a main checkout's:
a linked worktree's sandbox may only read that one. Each writes through its own dot-named temporary file (`layers.write_stamp`).
A layer holding only such bookkeeping (`layers.BOOKKEEPING`, including the gateway's and `skill-lock`'s `run/`) never takes over as the worktree's configuration layer,
so `setup config` run from a worktree still writes to the main checkout's personal layer, which every worktree inherits;
a layer that exists but cannot be listed still counts as the worktree's own.
Clearing an inherited welcome answer writes an `enabled` entry over it.

The `machine` finding `python-missing` (rules in the section of the same name) fires when `uv python find` finds no Python 3.14, the version the framework's uv-run tools require (`python_runtime.REQUIRED_PYTHON`, kept equal to the workspace's `.python-version` by a test).
Under the secure setup the sandbox cannot install one, since uv's interpreter directory is read-only to it, so the user runs `uv python install 3.14` in their own terminal.

The `machine` finding `inherited-path-symlink` (rules in the section of the same name) fires in a linked worktree of an adopted project
when one of the paths it inherits from the main checkout (`.apache-magpie-local`, `.claude/settings.json`, `.claude/settings.local.json`) is now a symlink,
or sits under one: `sandbox-add-project-root.sh` grants those reads only while they are not, and drops the grant on its next run.

**`machine`** findings are about the isolated (secure agent) setup on
this machine, reported only where it is used: `isolated-setup-changed` when
the fingerprint of the secure-setup files differs from the one the last
`setup-isolated-setup-update` run recorded, `isolated-setup-stale-scripts`
when a user-scope script copy is stale or unreadable from inside the sandbox, and
`isolated-setup-update-due` when that run or its last reminder is older
than `isolated_setup_update_interval_days` (default 7). The fingerprint
is computed on demand from the framework source, never committed:
from the checkout when it has it, else from a full framework copy a harness
keeps under the home directory (Claude Code's marketplace clone, Goose's
plugin clone, `~/.cache/apache-magpie/framework`, then the harness plugin
locations, newest first). Nothing in the environment steers it, so the
pre-flight and the `record-*` commands agree on the tree. With none, there
is no change report and only the timer applies.
`magpie-python -m setup_preflight.isolated record-update | record-reminder`
writes the stamp.

The `end-of-run` item `repo-hardening-due` (rules in the `repo-hardening` section) suggests `repo-hardening-audit` once a project has a `repo_health.hardening` block in `repo-health-config.md`.
It fires when the audit never ran, when `check_interval_days` (committed copy, default 28, `0` for no timer) have passed since the later of the last audit and the last suggestion, or when the inputs fingerprint in `repo-health-state.json` no longer matches the working tree; its facts carry the GAP count of the last audit.
It reads local files only and never runs the audit.
`magpie-python -m setup_preflight.repo_hardening record-suggestion` records `last_suggested_at` and the current fingerprint once the suggestion was shown; `--no-repo-hardening` leaves the item out.

`magpie-python -m setup_preflight.upgrade gather` prints, read-only, what
`setup-upgrade` decides its catalogue reads from: `layers`, `configured`,
the `install` branch (`local`, `marketplace`, `snapshot`, `none`),
`listing_known`, the project-scope findings, `shadowed` (personal files with
a committed file of the same path, and whether they are identical) and
`isolated` (`state`, `changed` since the last recorded update run, `due`,
and `attention`, the two combined for a setup in use).
A reminder that was only shown does not count as a check that ran.

**`end-of-run`** is the periodic `/magpie-setup:setup verify` suggestion, which
is settled when the run finishes rather than before it starts.

The other `end-of-run` finding is `oversize`, with its rules in the section of the same name.
It lists every `SKILL.md`, `AGENTS.md`, `CLAUDE.md` and `GEMINI.md` the current branch changed against its base
(the merge-base with the first of `upstream/HEAD`, `upstream/main`, `upstream/master`, `origin/HEAD`, `origin/main`, `origin/master`, `main` or `master` that exists, working-tree changes included)
that the change made bigger and that is now over budget:
a skill body over 5,000 tokens or its `name` + `description` + `when_to_use` over 200,
an instruction file over 40,000 characters, measured as `optimize-skill`'s `measure_skill.py` measures them.
A branch that shrinks a big file, symlinks, and the `.apache-magpie/` snapshot are left alone.
The agent proposes `optimize-skill` or `optimize-agents-md` once, after the requested work, and can hand the diagnosis
to the read-only `optimizer` agent the `magpie-utilities` plugin ships;
it records `acknowledged.oversize.<path>` as the file's digest, which suppresses that file until its content changes.
The tree's own git configuration names no program this check runs:
git runs with fsmonitor, hooks, filter drivers, external diff drivers and every transport off,
and a repository whose own configuration (included files and `config.worktree` too) defines a filter driver or a partial clone reports nothing.
A filter driver in the user's own configuration, such as Git LFS, leaves the check on, except for the files stored through it.
A tree that is not a git checkout, or has no base branch, reports nothing,
and `--no-oversize` leaves the check out.
The same measurement runs as a required pull-request check, [`skill-size`](../../.github/workflows/skill-size.yml):
`magpie-python -m setup_preflight.oversize --base <ref> [--format markdown]` exits 1 when a changed file grew past a budget,
ignoring acknowledgements, and a maintainer accepts the growth with the `skill-size-accepted` label.

## Two rules that are the reason this is code

**Unknown is never absent.** A plugin listing that could not be read is
`None`, not `{}`. Inside a sandboxed session the plugin cache is
read-denied and the running harness's own listing prints `[]`, which
reads exactly like "nothing installed"; acting on it would propose
installing a project's entire floor on every sandboxed run. An empty
*parsed* listing is treated as unknown for the same reason — it is
indistinguishable from the denied case.

**A dev build is a version like any other.** Nothing strips or rounds a
`.devN` segment. `0.2.0.dev202609110041` is below `0.2.0`, and `0.10.0`
is above `0.9.0` — the two orderings a string comparison gets wrong in
opposite directions.

## Delegation

`delegation.py` resolves which skill does a Magpie skill's work when the
project [delegates it to its own skill](../../docs/setup/agentic-overrides.md#delegate-to-the-projects-own-skill):
it reads the `delegate:` frontmatter block from `<override-name>.md` along
the override chain, the first layer that declares one winning, and
validates it strictly — an unknown key, a malformed line, a missing or
out-of-repository project skill, a Magpie skill named as the delegate, or a
merge that would `skip:` a pre-flight, golden-rule, confirmation, scrub or
privacy step is **refused whole**, and the framework default runs.

The pre-flight runs it on every invocation, uncached (it reads a handful of
small files), and adds **`skill`**-scope findings, all naming `step-13`:

- `delegated` — the invoked skill is delegated; `facts` is the resolution;
- `delegate-refused` — its delegate was declared and refused, with `reason`;
- `handoff-delegates` — the other delegated skills it may hand off to.

None appear when nothing is delegated, so the ordinary verdict stays `ok`.
The pre-flight passes a frontmatter `name:`; override files carry the
`skills/<name>` entry's name. `skill_names.py` maps one to the other and is
generated: `magpie-python -m setup_preflight.delegation write-names` rewrites it,
and a test fails when it is stale.

```bash
magpie-python -m setup_preflight.delegation resolve security-issue-triage
magpie-python -m setup_preflight.delegation list
magpie-python -m setup_preflight.delegation render --skill security-issue-triage \
    --delegate triage-reports --mode merge --step "magpie:Step 1 — Gather" --step "project:Reproduce"
```

### Discovery

`discovery.py` is the deterministic half of
[`setup delegate`](../../plugins/magpie-setup/skills/setup/delegates.md):
it lists the project's own skills (`.claude/skills/`, `.agents/skills/`,
`.github/skills/`, never `magpie-*` links or anything resolving outside the
repository), scores each against Magpie's skills by set overlap of names,
`description` + `when_to_use`, and step headings, and drafts a merged step
list from the two skills' headings. It writes nothing, and project skill
text is only tokenised and quoted.

```bash
magpie-python -m setup_preflight.discovery --project-root . --magpie-skills .apache-magpie/skills
magpie-python -m setup_preflight.discovery --project-root . --magpie-catalogue <file.json>
```

## Isolated-setup verification

`isolated_verify.py` is the mechanical half of
[`setup-isolated-setup-verify`](../../plugins/magpie-setup/skills/isolated-setup-verify/SKILL.md)
for Claude Code.
It decides checks 1 to 6, the static half of 8, and 11 from the merged settings files, the hook scripts, the shell rc files and the version commands,
and evaluates the conditions that make checks 9, 10, 12, 13, 15, 16, 17 and 19 apply (`n/a` when one does not).
The live probes (check 7, check 8's read and write) and the checks that need judgement stay with the skill.

```bash
magpie-python -P -m setup_preflight.isolated_verify check --project-root . [--framework <magpie-checkout>]
```

It prints `facts` and one `findings` entry per check, 1 to 19, with a `status`
(`pass`, `fail`, `warn`, `n/a`, `unchecked`, `unknown` or `manual`) and its `evidence`.
`unknown` means an input could not be read from where it ran, usually the sandbox's read-deny on the home directory:
`unreadable` names it, and `see` the section of the skill's
[`manual-checks.md`](../../plugins/magpie-setup/skills/isolated-setup-verify/manual-checks.md)
or `conditional-checks.md` the agent finishes it with.
It writes nothing and reaches no network; besides reading files it runs `git`, `claude --version`, and on Linux `bwrap --version` and `socat -V`,
and it prints no shell rc line other than the matched `source` and `alias` lines.

## Repo-health state

`repo_health_state.py` reads and writes `repo-health-state.json`, the repo-health family's state, next to `reconciled.json` in this checkout's own personal layer (`layers.stamp_dir`).
The layout and the schedule are those of the [repository hardening design](../../docs/designs/2026-12-12-repo-hardening.md#schedule-and-state); the file carries `"schema_version": 1`.

- `load(root)` returns the empty state when the file does not exist.
  A file that is not valid JSON, has another `schema_version` or an unexpected shape raises `StateError`, and `save` refuses to replace it.
- `save(root, state)` writes a temporary file in the same directory, syncs it and renames it over the old one, so the file is either the old or the whole new content; the file is mode 0600.
- `record_check(state, results, catalogue_version, fingerprint, now)` and `record_suggestion(state, now)` return an updated copy.
- `inputs_fingerprint(root)` is `sha256:<hex>` over the paths and contents of `.asf.yaml`, `.github/workflows/**`, `.github/actions/**`, `.github/dependabot.yml` (or `.yaml`), `CODEOWNERS` (root, `.github/`, `docs/`) and `SECURITY.md` (root, `.github/`).
  It reads the working tree only; a missing input contributes a fixed marker, and links are recorded, not followed.
- `is_due(state, interval_days, current_fingerprint, now)` returns `(due, reason)`: due when the fingerprint changed, when `interval_days` passed since the later of `last_checked_at` and `last_suggested_at`, or when neither was recorded.
  An interval of 0 turns the timer off, and then only a changed fingerprint makes the check due.

The file is bookkeeping (`layers.BOOKKEEPING`), so writing it never makes a personal layer look configured.

## Tests

```bash
uv run --directory tools/setup-preflight --project . python -m pytest
```

Each test is named for the rule it pins. A failure is a change to what
every skill does before it runs, not merely a refactor.
