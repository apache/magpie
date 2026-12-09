<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Dashboard generator](#dashboard-generator)
  - [Prerequisites](#prerequisites)
  - [Layout](#layout)
  - [Invocation](#invocation)
  - [Contract](#contract)
  - [When to use which](#when-to-use-which)
  - [Determinism and escaping](#determinism-and-escaping)
  - [Cross-references](#cross-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Dashboard generator

**Capability:** substrate:analytics

**Harness:** agnostic

Deterministic reference implementations of the dashboard that
[`issue-reassess-stats`](../../plugins/magpie-issue/skills/reassess-stats/SKILL.md)
produces. Adopters who want CI-rendered dashboards (refreshed on
schedule, published as a build artefact) use one of these
reference scripts instead of invoking the agent.

The agent-emitted version (via the skill) is the **default**; the
reference implementations are a *deterministic* alternative for
adopters who want byte-for-byte reproducibility (CI pipelines,
audit trails).

## Prerequisites

- **Runtime:** Python 3.11+, standard library only; no install step.
- **CLIs:** None beyond the runtime.
- **Credentials / auth:** None.
- **Network:** None — reads local `<campaign-dir>/<KEY>/verdict.json`
  files and emits self-contained HTML (inline CSS, no JS, no external
  assets).

## Layout

```text
tools/dashboard-generator/
├── README.md          (this file)
└── reference.py       (reference implementation — Python stdlib only)
```

## Invocation

```bash
magpie-python tools/dashboard-generator/reference.py <campaign-dir> [--output <file>]
```

Reads `<campaign-dir>/<KEY>/verdict.json` files, computes the
dashboard payload per
[`issue-reassess-stats/aggregate.md`](../../plugins/magpie-issue/skills/reassess-stats/aggregate.md),
and emits the HTML per
[`issue-reassess-stats/render.md`](../../plugins/magpie-issue/skills/reassess-stats/render.md).

Without `--output`, HTML is written to stdout.

## Contract

The reference implementation matches the agent-emitted output for:

- Section ordering (hero cards → health → action → closure →
  new-issue → tracker-hygiene → per-component → oldest →
  per-issue table → methodology).
- Hero-card values and colour-coding thresholds.
- Health-rating thresholds.
- Recommendation rules (the 7-rule table in `render.md`).

The reference implementation deliberately does **not** match
free-form prose (e.g., the per-issue *"notes"* summary). For prose-
heavy dashboards, the agent-emitted version is better.

## When to use which

| Use case | Choice |
|---|---|
| Interactive maintainer view, one-off | Skill (`issue-reassess-stats`) |
| CI pipeline, scheduled refresh | Reference implementation |
| Reproducible audit dashboard | Reference implementation |
| Custom layout for one campaign | Skill (with overrides) |

## Determinism and escaping

Campaign subdirectories are read in sorted order, and the candidate
lists and per-issue table are sorted by issue key, so the same
campaign always renders byte-for-byte the same HTML.
Every value taken from a `verdict.json` is HTML-escaped.
A `verdict.json` that fails to parse, or whose top level is not an
object, is skipped and listed in the footer instead of aborting the run.

Implementations in other languages are welcome via PR, as long as they:

1. Match the section ordering and threshold values.
2. Accept the same CLI shape (`<campaign-dir> [--output <file>]`).
3. Produce self-contained HTML (inline CSS, no JS, no external
   assets).

## Cross-references

- [`issue-reassess-stats`](../../plugins/magpie-issue/skills/reassess-stats/SKILL.md) —
  the agent-emitted version of the same dashboard.
- [`issue-reassess-stats/render.md`](../../plugins/magpie-issue/skills/reassess-stats/render.md) —
  the layout contract the references implement.
- [`<project-config>/reproducer-conventions.md`](../../plugins/magpie-setup/templates/reproducer-conventions.md) —
  the campaign directory layout.
