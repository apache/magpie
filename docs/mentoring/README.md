<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Agentic Mentoring skill family](#agentic-mentoring-skill-family)
  - [Install & first runs](#install--first-runs)
  - [Skills](#skills)
    - [What each skill covers](#what-each-skill-covers)
  - [Adopter contract](#adopter-contract)
  - [Status](#status)
  - [Cross-references](#cross-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Agentic Mentoring skill family

> **Scope.** Works on any project, ASF or not — no
> Apache-Software-Foundation-specific assumptions baked in.

Maintainer-facing skills that join contributor threads in a teaching
register, author newcomer-ready issues, curate the existing backlog for
newcomers, orient first-time contributors, explain issue context to
newcomers, surface pull requests worth studying, and track a contributor's readiness path to committer nomination.
Seven skills shipped at `experimental`.

MISSION names Agentic Mentoring as the highest-value project-side mode and the one
off-the-shelf agent tooling skips. The framework lands the spec — tone guide,
hand-off protocol, adopter contract — and the skill implementations together,
so the project's tone choices are reviewable independently of runtime
behaviour and can be evolved without editing the skill body.

> [!TIP]
> **Why this family**
> - First-time contributors get a real welcome that names what their PR changed, not a template
> - An issue explained to a newcomer in a teaching register — what breaks, where, and how to check
> - Good first issues that are actually finishable, and the ones that only need a sentence to become so

## Install & first runs

[Install & first runs](install.md) has the install command for this family,
the files to configure before the first run, and the skills to try first.

## Skills

| Skill | Purpose | Status |
|---|---|---|
| [`pr-management-thread-mentor`](../../plugins/magpie-pr-management/skills/thread-mentor/SKILL.md) | Draft a teaching-register comment on a single GitHub issue or PR thread; waits for maintainer confirmation before posting. | experimental |
| [`good-first-issue-author`](../../plugins/magpie-mentoring/skills/good-first-issue-author/SKILL.md) | Draft one net-new good first issue from a supplied gap or small task; a suitability gate and R1–R9 readiness checklist gate the draft; waits for maintainer confirmation before filing via `gh`. | experimental |
| [`mentoring-welcome`](../../plugins/magpie-mentoring/skills/welcome/SKILL.md) | Draft a first-contact orientation comment for a first-time contributor on a newly opened issue or PR; checks the author's first visible issue or PR when GitHub returns `NONE`; skips repeat contributors. | experimental |
| [`newcomer-issue-explainer`](../../plugins/magpie-mentoring/skills/newcomer-issue-explainer/SKILL.md) | Explain a single issue's context, relevant code paths, and expected approach to a newcomer who has claimed it; teaching register, never gatekeeps. | experimental |
| [`newcomer-pr-discovery`](../../plugins/magpie-mentoring/skills/newcomer-pr-discovery/SKILL.md) | Discover merged or open pull requests worth studying for new contributors; returns a ranked, annotated list with learning value, code areas, links, and explicit evidence notes; read-only. | experimental |
| [`good-first-issue-sweep`](../../plugins/magpie-mentoring/skills/good-first-issue-sweep/SKILL.md) | Sweep the open issue backlog for existing issues that could be labelled as good first issues; scores each against the G1–G7 suitability rubric and classifies as READY / NEAR-MISS / SKIP; proposes labels only after explicit maintainer confirmation. | experimental |
| [`contributor-to-committer`](../../plugins/magpie-contributor-growth/skills/contributor-to-committer/SKILL.md) | Read-only brief showing a contributor's GitHub activity next to the adopter's committer/PMC reference levels as plain numbers with the difference; surfaces information only — no ranking, status, or readiness verdict, the PMC decides. (`family: contributor-growth` — cross-listed here for the mentoring path continuity.) | experimental |

All seven skills are read-only on tracker state or draft-then-confirm: no
skill posts, labels, closes, or files anything without explicit maintainer
confirmation in-session.

### What each skill covers

- **`pr-management-thread-mentor`** — the thread-level Agentic Mentoring skill. Invoke it with `/magpie-pr-management:thread-mentor`. The `magpie-pr-management` plugin provides it. It reads an
  issue or PR thread, decides whether a teaching-register intervention is
  warranted (clarifying question, convention pointer, paired example from a
  prior PR), drafts the comment, and waits for maintainer confirmation before
  posting. Never reviews code, routes PRs, or authors fixes — those are Agentic Triage
  and Agentic Drafting respectively.
- **`good-first-issue-author`** — the issue on-ramp skill. Takes a maintainer-
  supplied gap or small task, applies a suitability gate (too large, security-
  sensitive, or requiring a design decision → decline), runs through R1–R9
  readiness criteria, and drafts one self-contained issue a newcomer can pick
  up without prior repo context: scope, code pointers, contributing-doc links,
  acceptance criteria, and a rough effort estimate.
- **`mentoring-welcome`** — the first-contact skill.
  A maintainer can invoke it as soon as a first-time contributor opens an issue or PR.
  When GitHub returns `NONE`, it checks that this is the author's first visible issue or PR in the repository.
  Drafts a lightweight orientation comment (contributing-guide link,
  community-norm pointers, expected next steps).
  Skips repeat contributors silently and hands security-sensitive threads to a maintainer.
- **`newcomer-issue-explainer`** — the issue-context skill. When a newcomer
  claims a good-first-issue, explains the relevant code paths, project context,
  and expected approach in a teaching register.
- **`newcomer-pr-discovery`** — the study-PR discovery skill. Helps new
  contributors find merged or open pull requests worth studying in `<upstream>`,
  returning a ranked, annotated list with learning value, relevant code areas,
  links to the PR and supporting code, and explicit evidence-limitation notes.
  Distinguishes merged PRs from open ones and never recommends contributing to
  an open PR or modifies PR state.
- **`contributor-to-committer`** — the activity-brief skill. Takes a
  GitHub handle, fetches their public activity on `<upstream>`, and shows it
  next to the adopter's committer or PMC reference levels from
  `committer-readiness.md`, as plain numbers with the difference. It only
  surfaces information: no status, band, ranking, or readiness verdict —
  the PMC decides. Read-only; never opens a nomination
  thread, sends a message, or modifies any record.
- **`good-first-issue-sweep`** — the backlog-curation skill. Sweeps the
  open issue backlog and scores each issue against the G1–G7 suitability
  rubric (scope, self-containment, code pointer, small effort, no security
  sensitivity, no architectural decision, no deprecation decision).
  Classifies each as READY (propose the GFI label), NEAR-MISS (surface
  specific edits that would make it GFI-ready), or SKIP (not suitable).
  Complements `good-first-issue-author`: the sweep stocks the on-ramp queue
  from existing work; the author creates net-new issues from supplied gaps.
  Read-only; proposes labels only after explicit maintainer confirmation.

## Adopter contract

The generated table under
[*Before the first run*](install.md#before-the-first-run) lists every file these skills
read. The [spec's adopter-contract section](../../tools/spec-loop/specs/mentoring-mode.md#adopter-contract) documents
the keys inside each one.

## Status

**Experimental.** Seven skills shipped. No adopter has run the full
contributor-to-committer interaction path under evaluation conditions yet;
shape may change between framework versions.

To provide pilot feedback, copy
[`docs/pilot-report-template.md`](../pilot-report-template.md) into your
project notes, fill in each section, and optionally validate the filled-in
report with:

```bash
uv run --project tools/pilot-report-validator pilot-report-validate <your-report.md>
```

## Cross-references

- [`MISSION.md` § Agentic Mentoring](../../MISSION.md#technical-scope) —
  mode definition, contributor-empowerment framing.
- [`docs/modes.md` § Mentoring](../modes.md#mentoring) —
  current implementation status.
- [`mentoring-mode.md`](../../tools/spec-loop/specs/mentoring-mode.md) — full Agentic Mentoring spec: tone guide, hand-off
  protocol, adopter contract.
- [`projects/_template/README.md`](../../plugins/magpie-setup/templates/README.md) —
  adopter scaffold index.
- [Project rules](../setup/agentic-overrides.md) —
  the override mechanism every skill in this family supports.
