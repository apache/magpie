---
# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
name: list-skills
family: utilities
mode: Meta
description: |
  Print a human-readable index of every skill installed for this
  repository, grouped by the family each one declares, with the name to
  invoke it by and the first sentence of its `description`. Generated on
  every run from live `SKILL.md` frontmatter, so it never goes stale.
when_to_use: |
  Invoke when a human asks *"what skills are available"*, *"list the
  skills"*, *"show me the skills in this repo"*, or *"give me a table of
  contents for the skills"*.
  Invocation names differ per install: `/magpie-utilities:list-skills` on
  a Claude Code marketplace family-plugin install, `/magpie-list-skills` on the
  pinned snapshot or self-adoption, and `$magpie-list-skills` on Codex.
  If the runtime or installed name is unknown, name the `list-skills` skill and ask the user.
  This is a help-style overview for humans — agents route via the live
  frontmatter `description` field directly.
capability: capability:stats
surface_hash: sha256:5b9c9751b398f81b
license: Apache-2.0
---

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- Placeholder convention (see AGENTS.md#placeholder-convention-used-in-skill-files):
     <project-config> → per file: the personal layer, else `.apache-magpie-overrides/`
     <tracker>        → value of `tracker_repo:` in <project-config>/project.md
     <upstream>       → value of `upstream_repo:` in <project-config>/project.md
     <framework>      → `.` standalone, `.apache-magpie/` (snapshot),
                        `~/.cache/apache-magpie/framework/current` (marketplace) -->

# list-skills

<!-- BEGIN MAGPIE PREFLIGHT — generated from tools/dev/preflight-block.md -->

## Pre-flight — is this project set up?

Do this **first, before anything else in this skill**, and do it silently.
One command answers it and carries its own rules.

Run the checker with this skill's own frontmatter `name:` and
`surface_hash:`, one `--requires` for each `requires_config:` entry, and the
directory this skill was loaded from in `MAGPIE_SKILL_DIR` (the harness names
it, e.g. Claude Code's "Base directory for this skill"; leave the variable
out when you do not know it):

```bash
PYTHONPATH="$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' "$HOME/.cache/apache-magpie/preflight" projects setup_preflight root-id)" \
  MAGPIE_SKILL_DIR="<this skill's directory>" \
  magpie-python -P -m setup_preflight --skill <name> --hash <surface_hash> [--requires <file>]...
```

`MAGPIE_SKILL_DIR` tells the checker which Magpie version this session runs:
the checker is one per-user copy, so it cannot tell on its own when sessions
on different versions are open. It is a variable, not a flag, so a checker
installed before it existed ignores it instead of failing.

The path finds the checker `setup config` installed under your
per-user `~/.cache/apache-magpie/preflight/`: this project's own copy in
`projects/<key>/` when there is one installed for this very tree (its
`root-id` matches), else the shared copy. Pre-flight imports
the checker only from outside the opened project: `magpie-python` never runs
the project's own Python, `-I` picks the
directory with the standard library alone, `-P` keeps the working tree off
the import path, and no directory inside the project is on it — not even its
`.git/` or `.svn/`, which a checkout or a tarball can carry as plain files.
Never add one.

- **`{"verdict": "ok"}`** → **silent**. Continue into the work the user
  asked for and say nothing about pre-flight. This is the ordinary answer.
- **`{"verdict": "action", ...}`** → each finding names a section, and
  `rules` carries that section's text. Follow it. The `facts` are the
  inputs; what to propose, and what may not be done, are in the rules
  rather than here. **Act on a finding only through its rules.**
- **`magpie-python` not found, or a `magpie-python:` message** → propose
  `setup-upgrade` for the install commands (in that skill, go on),
  then carry on without the checker.
- **The command did not run at all** — no such module, a non-zero exit — →
  never read that as a pass, and do not re-derive the check
  by hand: it lives in code so that there is one version of it. If the
  project has **no** `.apache-magpie.lock`, `.apache-magpie-overrides/`,
  or personal layer (any of the directories below),
  nothing has been set up here and there is
  nothing to reconcile — resolve this skill's `requires_config:` entries
  yourself (first match wins: `<git-common-dir>/apache-magpie/<file>`
  or, in a Subversion working copy, `.svn/apache-magpie/<file>`; then a legacy
  in-tree `.apache-magpie-local/<file>`; then `.apache-magpie-overrides/<file>`), stay silent if they all resolve, and
  run `setup config` for this skill if any does not, which also
  installs the checker. Otherwise the project *is* set up and its checker
  is missing or stale: say so, propose `setup config` to install
  it or `setup update` to refresh it, and carry on with the work.

**Never run `setup adopt` unattended** — not from a finding, not
later in the run, whatever else this skill is doing. It commits a
recommendation into every contributor's checkout and is the maintainers'
decision, taken with the other maintainers.

Report only when a check fails, or when the user asked what state the project
is in. `setup verify` is the full diagnostic.
The skill references above and in the rules use runtime-neutral names
(`setup` with its argument, and `setup-upgrade` for the separate upgrade skill).
Skill names differ on this install; present them with the invocation spelling this runtime answers to:
on a Claude Code marketplace install `/magpie-setup:setup` and `/magpie-setup:upgrade`;
on a pinned-snapshot or self-adopted install `/magpie-setup` and
`/magpie-setup-upgrade`; on Codex `$magpie-setup` and `$magpie-setup-upgrade`.
Other setup-family skills follow the same pattern (`/magpie-setup:<alias>`,
`/magpie-<flat-name>` and `$magpie-<flat-name>`), and other framework skills use
`/magpie-<family>:<alias>`, `/magpie-<flat-name>` and `$magpie-<flat-name>`.
Keep the argument (`config`, `update`, `verify`) after the name.
If the runtime or installed name is unknown, name the skill and argument and
ask the user instead of printing a command that may not exist.
If a referenced skill is not installed or its name is ambiguous, report that
instead of choosing another skill. Naming a skill never authorizes running it:
keep the user's explicit invocation and confirmation gates.

<!-- END MAGPIE PREFLIGHT -->

<!-- BEGIN MAGPIE BLOCK: sandbox-golden-rule — generated from tools/dev/blocks/sandbox-golden-rule.md -->

**Golden rule — a step the sandbox blocks becomes a vetted operation, never
a bypass.** This holds for the whole run. When anything you need to do fails
on a sandbox restriction (a blocked host or transport, a read-only path, a
denied credential or socket):

1. Never leave the sandbox for it: no sandbox-disabling flag, and no wider
   exclusion or allow rule proposed as the fix.
2. Look for a route that stays safe: a spelling the sandbox allows (fetch in
   the main checkout, rewrite history in a scratch clone), or a vetted
   operation that already covers it (`vetted-op-read`, `vetted-op`,
   `vetted-op-tracker`, `vetted-op-git`), launched with the literal `~` path.
   Publishing a change is covered end to end by `vetted-op-git`:
   `git-worktree-add`, `git-fetch`, `git-stage`, `git-commit`,
   `git-push-branch`, `git-pr-create`. Run the checks in the sandbox first
   with `vetted-op-checks` (`git-commit` refuses what they did not pass),
   and never hand those steps to the user as commands to paste.
3. If none exists, do the rest of the work, give the user the one command to
   run this time, and propose `setup-upstream-fix` for it: a
   closed-shape vetted operation (fixed argv, validated parameters, destination
   from the approved policy, no repository code or configuration steering it,
   behind a confirmation) or a documented in-sandbox route. Opening that PR
   needs the user's go-ahead, like any other publication.

<!-- END MAGPIE BLOCK: sandbox-golden-rule -->

Print a human-readable index of the skills installed for this
repository, generated on every run from live `SKILL.md` frontmatter —
there is no cached copy to keep in sync. The skill exists for humans;
agents route invocations via the same frontmatter the script reads, so
this skill is purely informational.

What counts as "installed" depends on how Magpie was put in
place, so the script covers each shape and labels which one
each entry came from:

| Install | Where the skills live | Invocation shown |
|---|---|---|
| Pinned snapshot | `.agents/skills/` plus the per-agent relays beside it | `/magpie-<skill>` |
| Framework checkout | the repo's own `skills/` | `/magpie-<skill>` |
| Marketplace plugin | the plugin cache this script runs from, and its sibling plugins | `/<plugin>:<skill>` |
| Antigravity plugin | the copy of the repository this script runs from, under `~/.gemini/config/plugins/<plugin>/` | `/<plugin>:<name>`, after the skill's frontmatter `name:` |
| Pi package | the clone this script runs from, under Pi's `git/` directory (`~/.pi/agent/git/github.com/apache/magpie/`) | `/skill:<name>`, after the skill's frontmatter `name:` |

---

## Prerequisites

- Python 3.14 via `uv`. Nothing else — the script is
  stdlib-only, as `skills/pyproject.toml` requires of every
  helper script in this tree, and declares that contract in
  [PEP 723](https://peps.python.org/pep-0723/) inline metadata.
  It runs with `magpie-python`, whose `uv`-backed launcher finds
  an installed Python 3.14, and needs no packages.

---

## Step 1 — Run the listing script

Run the bundled script and present its output to the user
verbatim:

```bash
magpie-python .claude/skills/magpie-list-skills/scripts/list_skills.py
```

Run that command **literally**, as written — do not expand it to
an absolute path. It is a repository-relative path that resolves
under both install methods that put skills in the repository: a
pinned snapshot install and the framework checkout both carry
`.claude/skills/magpie-list-skills` as a symlink onto the real
skill directory.

For a layout that puts each description on its own indented line
(easier to read when descriptions are long), pass `--verbose`; to
inspect a repository other than the enclosing one, pass `--root`:

```bash
magpie-python .claude/skills/magpie-list-skills/scripts/list_skills.py --verbose
magpie-python .claude/skills/magpie-list-skills/scripts/list_skills.py --root /path/to/repo
```

**Marketplace installs are the one exception.** They write nothing
into the repository, so that path does not exist — the skill lives
in the plugin cache. Build the command from the base directory
reported for this skill instead, written exactly as reported. The
plugin directory is that base directory without its trailing
`/skills/list-skills`; do not write it with `..`:

```bash
sh <the plugin directory>/launcher/magpie-python <the base directory reported for this skill>/scripts/list_skills.py
```

A bare `python3` can be older than the 3.14 the script needs, and
`magpie-python` may not be on PATH in a marketplace install. The
plugin ships its own launcher copy, as the `/magpie-skills` mod uses.
Append `--verbose` or `--root` to it as in the commands above.

An Antigravity plugin install is the same case: the skill lives in
the copy of the repository Antigravity keeps under
`~/.gemini/config/plugins/`. Build the command from the reported
base directory the same way, but run it with `magpie-python` from
`PATH` (the Antigravity guard hook already needs it there), not
`sh <the plugin directory>/launcher/magpie-python`, and append `--verbose`
or `--root` in the same way:

```bash
magpie-python <the base directory reported for this skill>/scripts/list_skills.py
```

A Pi package install is the same case again.
The skill lives in the clone Pi keeps under `~/.pi/agent/git/`, and the Pi extension already needs `magpie-python` on `PATH`, so run the same command.

The script:

- resolves the repository from `git rev-parse --show-toplevel`
  (or `--root`), **not** from its own location — under a
  per-family plugin install its own location is one family, not
  the whole install;
- walks the agent-target directories that install writes into
  (`.agents/skills/` and its relays — the registry in
  [`../../../magpie-setup/skills/setup/agents.md`](../../../magpie-setup/skills/setup/agents.md) is the source of
  truth), the framework's own `skills/` when the repo is the
  framework checkout, the sibling plugins in the marketplace
  cache when it is running from one, and the copy's own `skills/`
  when it is running from an Antigravity plugin install or a Pi
  package install;
- de-duplicates by the name you would type, so relay directories
  collapse to one entry while a skill available from *two*
  install methods keeps both — they are two different things to
  type;
- groups by each skill's declared `family:` frontmatter key, per
  Golden rule 8. Family is **never** inferred from the name
  prefix: `repo-health` and `contributor-growth` span several
  prefixes, and `write-skill` is family `utilities`, not family
  `write`. A skill that declares no family lands in `other`;
- prints each entry with the first sentence of its description,
  then a summary of which install each entry came from.

---

## Step 2 — Hand the output to the user

Quote the script output back to the user as-is. Do not
paraphrase, summarise, or re-order — the value of this skill is
that the listing is the canonical, deterministic view of what
exists. If the user asks for more detail on a specific skill,
read that skill's `SKILL.md` and answer from it.

---

## Hard rules

- **Read-only.** This skill never edits, creates, or deletes
  files. It only reads `SKILL.md` files under the install
  directories listed above.
- **No paraphrasing.** Always present the script output verbatim.
  Paraphrasing reintroduces the staleness this skill exists to
  prevent.

---

## References

- [`scripts/list_skills.py`](scripts/list_skills.py) — the
  listing script Step 1 invokes.
- [`AGENTS.md`](../../../../AGENTS.md#reusable-skills) — the
  framework's "Reusable skills" section, which explains the
  skills layout and frontmatter convention.
- [`../../../magpie-setup/skills/setup/agents.md`](../../../magpie-setup/skills/setup/agents.md) — the agent-target
  registry the discovery list mirrors.
- [`../../../../docs/setup/marketplace.md`](../../../../docs/setup/marketplace.md)
  — why the invocation name differs between install methods.
- [`write-skill`](../write-skill/SKILL.md) — sibling skill for
  authoring a new skill. Use it when the listing reveals a gap
  that warrants a new entry.
