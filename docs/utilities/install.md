<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Install & first runs](#install--first-runs)
  - [Before the first run](#before-the-first-run)
  - [Works well with](#works-well-with)
  - [Try these first](#try-these-first)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Install & first runs

Install just this family — one plugin, 8 skills. Discover, author, and maintain skills, and report framework bugs.

Once you have [added the marketplace](../setup/marketplace-install.md):

```text
/plugin install magpie-utilities@apache-magpie
```

New to Magpie? The [quick start](../quick-start.md) walks the whole path in
one place — install, the first `/magpie-setup:setup` run, and a recording of it
happening — plus the other agents and the secure-isolation setup to run next.

The first utilities skill you run opens with a one-minute
[welcome guide](../../plugins/magpie-setup/skills/setup/setup_preflight/guides/utilities.md):
the typical flow, what needs configuring, what to ask it, and how to make it yours.
Dismiss it, or hide it for good, from its last line;
*"show the utilities welcome again"* or `/magpie-setup:welcome-guide utilities` brings it back.

## Before the first run

<!-- BEGIN generated: skill-config (tools/dev/check-skill-config.py --fix) -->

**Nothing here has to be configured.** These skills read the file below
when it exists — yours in your personal layer or the project's in
`.apache-magpie-overrides/` — and fall back to a documented default when
it does not.

**Optional.** Each has a documented fallback; absent, the skill still runs.

| File | What it carries | Read by |
|---|---|---|
| [`project.md`](../../plugins/magpie-setup/templates/project.md) | Project manifest. Identity, repositories, mailing lists, tools enabled, CVE tooling, GitHub project-board + issue-template field declarations. The single file every skill reads to resolve project-scoped references. | `list-skills`, `optimize-agents-md`, `optimize-skill`, `prepare-for-agents`, `report-framework-issue`, `skill-reconciler`, `write-skill` |

<!-- END generated: skill-config -->

<!-- BEGIN generated: companion-skills (tools/dev/check-companion-skills.py --fix) -->

## Works well with

Third-party packages, none of them required: this family works with none of
them installed, and Magpie neither bundles nor depends on any. They are named
because they are what a maintainer goes looking for next, and because the
answer differs by agent.

**[Superpowers](https://github.com/obra/superpowers)** — obra (community)

A skills library and development methodology: brainstorming, plan writing, subagent-driven execution, systematic debugging.

*With this family:* write-skill and optimize-skill author Magpie skills; Superpowers' brainstorming and plan-writing skills are the discipline for deciding what a skill should do before writing it.

Available on **Claude Code**, **OpenAI Codex CLI**, **VS Code / GitHub Copilot**, **Google Antigravity**, **Cursor**, **OpenCode**.

Installing it means first adding a marketplace Magpie does not publish — `obra/superpowers-marketplace`. The install flow asks before it does, and names whose it is.

Ships a plugin manifest per harness and one shared skills/ tree, the same shape Magpie uses, so it is not a Claude Code-only package.

Install commands per agent are in
[**Companion skill packages**](../setup/companion-skills.md).

<!-- END generated: companion-skills -->

## Try these first

*Illustrative shapes, not real transcripts — your output will differ. Nothing
below sends, merges, or posts anything without you confirming it.*

**List everything installed.**

```text
/magpie-utilities:list-skills
```

![A list-skills run grouping the installed skills by family, each with the name to invoke it by and the first sentence of its description](../../assets/quickstart/families/utilities/list-skills.svg)

**Prepare a repository for agents.**

```text
/magpie-utilities:prepare-for-agents
```

![A prepare-for-agents run that scored the repository's agent readiness check by check, from adoption to an AI-contribution policy, and planned one phase per commit, each handed to an existing skill and waiting for confirmation](../../assets/quickstart/families/utilities/prepare-for-agents.svg)

**Make AGENTS.md cheaper to load.**

```text
/magpie-utilities:optimize-agents-md
```

![An optimize-agents-md run that set up an eval baseline for the file, pinned its high-stakes sections, and proposed three passes, each proved by a rule inventory and the evals before it is kept](../../assets/quickstart/families/utilities/optimize-agents-md.svg)

**Author a new skill.**

```text
/magpie-utilities:write-skill
```

![A write-skill run that scaffolded a new skill in its family plugin, passed the validator, and flagged a description over its always-on budget](../../assets/quickstart/families/utilities/write-skill.svg)

**Make a skill leaner.**

```text
/magpie-utilities:optimize-skill
```

![An optimize-skill run that measured a skill over both token budgets, listed the smells with the pass for each, and left the choice of passes to the maintainer, each validated before and after](../../assets/quickstart/families/utilities/optimize-skill.svg)

**Reconcile two copies of a skill.**

```text
/magpie-utilities:skill-reconciler skills/changelog fork/changelog
```

![A skill-reconciler run comparing a framework skill with a fork: one safety-baseline difference to fix, one drift to port, three allowed differences left in place, and neither copy edited](../../assets/quickstart/families/utilities/skill-reconciler.svg)

**Sweep the framework before a release.**

```text
/magpie-utilities:pre-release-sweep
```

![A pre-release-sweep run: findings by area, each re-read on main, a plan of one small PR per concern with the spec sync last, issue close-outs drafted, and nothing branched until the plan is approved](../../assets/quickstart/families/utilities/pre-release-sweep.svg)

**Report a framework bug upstream.**

```text
/magpie-utilities:report-framework-issue
```

![A report-framework-issue run that scrubbed the report for a public issue, found no existing one in the framework repository, and drafted a bug report to open in the browser](../../assets/quickstart/families/utilities/report-framework-issue.svg)
