<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [`symlink-lint`](#symlink-lint)
  - [Rules](#rules)
  - [Prerequisites](#prerequisites)
  - [How to use](#how-to-use)
  - [Wiring](#wiring)
  - [Tests](#tests)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `symlink-lint`

**Capability:** substrate:framework-dev

**Harness:** agnostic

Lints the framework's **self-adoption skill symlinks** — the canonical
`.agents/skills/` links and their relays — against three invariants. This is
the single place the rationale lives; the module, the prek hook, and the
error output all point back here.

The framework's wiring is **one-directional** (see
[`skills/setup/agents.md`](../../plugins/magpie-setup/skills/setup/agents.md)): the canonical
link lives under `.agents/skills/` and points *into* the source tree, and
every other agent dir (`.claude/`, `.github/`, `.windsurf/`, `.goose/`,
`.kiro/`, …) carries a thin relay that points at the canonical entry.

## Rules

1. **No cycles.** A symlink must not resolve to its own directory or an
   ancestor of it. Such a link makes a recursive `**/SKILL.md` scanner that
   follows symlinks (opencode's skill loader does) re-enter the directory
   until an internal depth cap, yielding looped paths like
   `skills/x/x/x/.../SKILL.md`. This rule is convention-agnostic — it names
   no agent dir, so a new one needs no change here.
2. **Relay correctness.** For a `magpie-<skill>` link under an
   `<agent>/skills/` directory: the canonical entry under `.agents/skills/`
   must point at `../../skills/<skill>`, and every other agent dir's relay
   must point at `../../.agents/skills/magpie-<skill>` (through the
   canonical, not straight at source). Catches relays that bypass
   `.agents/` — acyclic, so rule 1 alone would miss them.
3. **Completeness.** In the framework checkout (where `skills/` lives), every
   skill directory under `skills/` must have its canonical
   `.agents/skills/magpie-<skill>` entry, and every wired agent directory
   must relay the full canonical set. Catches new skills that landed
   without their self-adoption symlinks. Adopter checkouts (where
   `skills/setup/SKILL.md` is absent) are exempt.

**Dangling / unresolvable links are skipped** by rules 1–2, never flagged:
an adopter's canonical links legitimately dangle until the gitignored
`.apache-magpie/` snapshot is installed. Broken-target detection is
`setup verify`'s job.

4. **Release archive is extractor-safe** (run with `--archive`). Builds the
   source archive exactly as the release does — `git archive
   --worktree-attributes` of the *staged* tree (`git write-tree`), honouring
   `.gitattributes` `export-ignore` — then rejects any symlink in it that a
   safe extractor refuses:
   - **chain** — the link's target is itself a symlink. A validator that
     will not follow a symlink-to-symlink (ASF's [ATR](https://release-test.apache.org/)
     upload validator does exactly this) reads the target as escaping the
     extraction directory and rejects the whole upload. This is the shape
     that `-1`'d an RC: the `.claude` / `.github` / `.kiro` relay dirs chain
     through `.agents/`, so they are `export-ignore`d and only the single-hop
     `.agents/skills/*` view (which points straight at real `skills/*`)
     ships.
   - **dangling** — the link's target is absent from the archive (its real
     file got `export-ignore`d), orphaning the link.

   Unlike rules 1–3 this inspects the archive, not the working tree, so a
   dangling link here *is* a defect — it means the RC would ship a broken
   link. Runs as the `symlink-lint-archive` hook (below); `release-verify-rc`
   re-checks the same property against the unpacked tarball before the
   `[VOTE]`.

## Prerequisites

- **Runtime:** Python 3.14 via `uv` (stdlib only) — no third-party dependencies; run it with `magpie-python -m symlink_lint`, or as the console script `symlink-lint`.
- **CLIs:** `git` (optional) — locates the repo root via `git rev-parse --show-toplevel`; falls back to the current working directory.
- **Credentials / auth:** None.
- **Network:** None.

## How to use

```bash
PYTHONPATH=tools/symlink-lint/src magpie-python -m symlink_lint           # rules 1–3 (working tree)
PYTHONPATH=tools/symlink-lint/src magpie-python -m symlink_lint --archive  # rule 4 (release archive)
# or, once the workspace is synced:
uv run --project tools/symlink-lint symlink-lint
```

Exit `0` if clean; `1` otherwise, with each offender printed to stderr.

## Wiring

Two [prek](https://github.com/j178/prek) hooks (`.pre-commit-config.yaml`):

- `symlink-lint` — rules 1–3, fired on changes under `skills/` or any
  agent-skills tree, and always on `prek run --all-files` (CI).
- `symlink-lint-archive` — rule 4 (`--archive`), fired whenever
  `.gitattributes`, any agent-view `skills/` tree, `skills/`, or
  `projects/_template/` changes (the inputs that shape the release archive),
  and always on `prek run --all-files`.

Behaviour is locked by the pytest suite under [`tests/`](tests/), run by the
workspace `pytest` hook + CI matrix.

## Tests

```bash
uv run --project tools/symlink-lint pytest
```
