---
# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
name: write-skill
family: utilities
mode: Meta
description: >-
  Write a new skill for the Apache Magpie framework, or bring an
  existing one up to current conventions. Scaffolds the directory,
  walks the house style and the prompt-injection defences, and
  validates before it ships.
when_to_use: >-
  When the user says "write a skill", "create a new skill", "add a
  skill for X", or wants an existing skill updated to the framework's
  current conventions. For making a skill leaner without changing what
  it does, use optimize-skill.
capability: capability:authoring
surface_hash: sha256:31626428a2545bce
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

# write-skill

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

Write a new framework skill, or bring an existing one up to current
conventions.

Three files carry the detail, each read when a step calls for it:
[`anatomy.md`](anatomy.md) (what a skill is made of, and the loading
model that decides where text belongs),
[`conventions.md`](conventions.md) (house style, placeholders, the
rules for skills that touch trackers or outside content), and
[`security-checklist.md`](security-checklist.md) (the nine
prompt-injection patterns in full). [`provenance.md`](provenance.md)
records where this skill came from.

To make an existing skill leaner without changing what it does, use
[`optimize-skill`](../optimize-skill/SKILL.md) instead. Step 7 runs it
against every new skill regardless.

## Step 1 — Get three concrete examples

Before writing anything, ask what the user will actually say, what the
agent does in response, and what the apply step is. Get three to five
real invocations, not paraphrases.

For `security-issue-import` they were: *"import new reports"* → scan for
unimported threads → propose a list → on `go`, create issues and
drafts. *"check for unimported security@ messages"* → the same.
*"import #<threadId>"* → one named thread.

If an example stays fuzzy, ask until it is concrete. A skill written
from vague examples produces boilerplate that helps nobody.

## Step 2 — Decide what goes where

For each example, sort the work into four buckets.

**Scripts** are the deterministic parts — anything easier in code than
in prose. **Siblings** hold schemas, tables, catalogues and rationale:
things a run needs sometimes, not always. **Assets** are templates the
skill writes out verbatim.

**Mods** — propose an additive Claude Code enhancement when an example spends a model turn on deterministic or presentational work: a zero-token *command* for a status or listing, a live progress *band*, a *pane* for item-by-item accept/skip choices, a *guard* for a fixed text check before a commit or push, or a *toast* for a wait notice.
A pane may present item-by-item choices and collect the maintainer's explicit decision; the skill applies it.
A mod never approves anything on its own, applies state changes, carries workflow logic or makes network calls.
Keep the skill's own step as the fallback so every harness completes the workflow without the mod.
Propose the mod only; land it as its own reviewed change in the skill family's plugin (`plugins/magpie-<family>/hooks/` in the framework; outside Magpie, the project's own plugin), following `<framework>/docs/when-to-use-mods.md` ([repository copy](../../../../docs/when-to-use-mods.md)) and the [`optimize-skill` mod pass](../optimize-skill/patterns.md#6-mod--move-deterministic-or-presentational-work-out-of-the-models-turn).

Most skills need a small `scripts/` and nothing else. Reach for a
sibling when a section runs past ~200 lines, or when only some runs need
it. [`anatomy.md`](anatomy.md) has the reasoning.

## Step 3 — Scaffold it

```bash
magpie-python <framework>/skills/write-skill/scripts/init_skill.py \
  <alias> --family <family>
```

`<alias>` is the frontmatter `name:` and must equal the directory the skill lives in.
In the framework repo that directory is `plugins/magpie-<family>/skills/<alias>/`, the script's default `--path`.
The skill's full name drops into the flat tree as a symlink, `skills/<skill-name>` → `../plugins/magpie-<family>/skills/<alias>`;
the alias is that name minus a leading family prefix (`issue-triage` → `triage`).
Run `magpie-python tools/dev/check-family-plugins.py`: it names any alias, symlink or manifest still out of line.
An adopter's own skill passes `--path` to its agent-skill directory instead.

This creates the directory, a `SKILL.md` with the frontmatter and
header comments the validator expects, and empty `scripts/` and
`assets/`. Skip this step for an existing skill.

## Step 4 — Write the body

Write the steps, the hard rules, and the references.
[`conventions.md`](conventions.md) is the house style: verb-first
voice, placeholders, one sentence per line, and what belongs in the
body versus a sibling.

Two things decide most of the shape. Every state-changing step is a
proposal the user confirms. Everything paid for on every invocation
must be worth that price — if a run rarely needs it, move it to a
sibling.

## Step 5 — Secure it, if it reads outside content

A skill reading Gmail, public PRs, mailing lists or findings files takes
the patterns in [`security-checklist.md`](security-checklist.md);
[`conventions.md`](conventions.md) summarises them. A skill reading only
framework files skips this step and says so in its body, so the next
reader knows the omission was deliberate.

## Step 6 — Validate

```bash
uv run --directory tools/skill-and-tool-validator --group dev \
  skill-and-tool-validate
```

It checks the frontmatter shape, placeholder discipline, the SPDX
header and internal links. Fix what it reports and run it again. CI
runs the same check, so a red skill does not merge.

When you land a proposed mod (its own change), run `claude plugin validate plugins/magpie-<family>/ --strict`, `claude plugin test plugins/magpie-<family>/`, `prek run check-claude-mods --hook-stage manual --all-files`, and `prek run check-claude-floor --hook-stage manual --all-files`.
Register it from the plugin's one hooks module, or create that module when the family has none; keep the single `modules` entry and the `hooks` object in `plugins/magpie-<family>/hooks/hooks.json`.
Give the mod its own section in [`docs/setup/secure-agent-setup.md`](../../../../docs/setup/secure-agent-setup.md); see [`Packaging, testing, and CI validation`](../../../../docs/when-to-use-mods.md#packaging-testing-and-ci-validation).

## Step 7 — Optimize before you ship

A skill is written to be understood, and first drafts explain too much.
Run [`optimize-skill`](../optimize-skill/SKILL.md) against what you just
wrote — always, not only when it feels long. This is part of writing a
skill, not a later cleanup someone may or may not get to.

It checks the new skill against the two budgets in that skill's *What
counts as small enough*: the body under 5,000 tokens, and
the always-on `name` + `description` + `when_to_use` under 200
([how it is measured](../../../../docs/mode-economics.md#always-on-skill-tokens)).
The second matters most. It is
paid in every session, for every skill at once, whether or not anyone
ever invokes this one — so a wordy description taxes people who will
never use the skill.

Take its restructuring passes; they move text without changing it. For
prose it offers the paragraph-by-paragraph rewrite, where you write the
words and it learns your style as it goes.

A new skill that cannot get under both budgets is usually doing two
jobs. Consider splitting it before accepting the size.

## Step 8 — Ship, then iterate

Use the skill on real work and watch where it goes wrong: a step whose
instructions were too loose, a missing reference, a script that would
have helped. Land each fix as its own change. The body is re-read on
every invocation, so a tightening here compounds.

When an adopter's `.apache-magpie-overrides/<skill-name>.md` has
accumulated something worth having upstream,
[`setup-override-upstream`](../../../magpie-setup/skills/override-upstream/SKILL.md)
walks the promotion.

## Hard rules

- **Every state-changing step is a proposal the user confirms.** No
  skill posts, edits or pushes on its own. This is the framework's
  load-bearing invariant.
- **Attacker-controlled text never enters a `gh` argument inside
  quotes.** Tempfile plus `-F field=@file`. Never `--body "$(cat …)"` —
  use `--body-file`. The exception is a regex-validated token such as
  `CVE-…`, where the validation is the gate.
- **`license: Apache-2.0` and a `capability:` in the frontmatter.** The
  validator enforces both. Pick capabilities from
  [`docs/labels-and-capabilities.md`](../../../../docs/labels-and-capabilities.md)
  and list all that apply rather than collapsing to one. If none fit,
  stop: either the taxonomy needs an entry or the skill is doing too
  much.
- **Credit adapted third-party content in
  [`NOTICE`](../../../../NOTICE).**
- **Never ship a skill that has not been through Step 7.** The budgets
  are the gate: body under 5,000 tokens, frontmatter under 200.

## References

- [`anatomy.md`](anatomy.md), [`conventions.md`](conventions.md),
  [`security-checklist.md`](security-checklist.md),
  [`provenance.md`](provenance.md) — this skill's detail files.
- [`scripts/init_skill.py`](scripts/init_skill.py) — Step 3's scaffold.
- [`optimize-skill`](../optimize-skill/SKILL.md) — making an existing
  skill leaner.
- [`AGENTS.md`](../../../../AGENTS.md) — framework authoring
  conventions and the external-content-as-data rule.
- [`tools/skill-and-tool-validator/`](../../../../tools/skill-and-tool-validator/)
  — Step 6's gate.
