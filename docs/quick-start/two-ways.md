<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Installation or Adoption?](#installation-or-adoption)
  - [A third step: prepare the repository for agentic contributions](#a-third-step-prepare-the-repository-for-agentic-contributions)

<!-- END doctoc -->

# Installation or Adoption?

**Installing** puts the **Apache Magpie Marketplace** and the plugins into
your agent and writes
nothing to any repository. That is what the steps below do, it is complete on
its own, and it is all most people ever need.

From here the two ways to use it differ in one thing only — whether anything is
committed for other people.

| | [**Individual use**](../setup/individual-use.md) | [**Team adoption**](../setup/team-adoption.md) |
|---|---|---|
| Who decides | You | The repo's maintainers |
| What it commits | Nothing — configuration lives in your clone's git directory, `<git-common-dir>/apache-magpie/` | The floor, and the project's configuration in `.apache-magpie-overrides/` |
| Which repos | Any — adopted or not, whether or not your teammates use Magpie | The one repo, for everyone who clones it |
| What a teammate sees | Nothing at all | The recommended plugins named in the repo, [installed once per clone](../setup/team-adoption.md#what-a-contributor-gets-on-clone) |
| Undone by | You, any time | A maintainer, via a PR |

**Individual use is the default, and it is not a waiting room.** You can work
this way indefinitely, on a repo whose maintainers have never heard of Magpie.
Nothing on this page asks the project for permission — including the
configuration a skill needs, which `/magpie-setup:setup config` writes into your
clone's git directory, where only your clone sees it. A skill that finds it missing runs
that itself.

**Adoption is a recommendation, not a restriction.** A repo that has adopted
Magpie gives contributors a sensible floor on clone — it never limits what
anyone may install for themselves, and it never obliges a contributor to use
what it recommends.

## A third step: prepare the repository for agentic contributions

Adoption decides which skills contributors' agents load.
It says nothing about whether the repository itself is ready for agents:
whether there is an `AGENTS.md` that names the right commands, whether every
agent's instruction file says the same thing, whether the project's own skills
fit their budgets, and whether the contributor docs say how AI-assisted work is
disclosed and reviewed.
That is a separate step, and the
[`prepare-for-agents`](../../plugins/magpie-utilities/skills/prepare-for-agents/SKILL.md) skill walks a
maintainer through it.

| | **Preparing for agentic contributions** |
|---|---|
| Who decides | The repo's maintainers |
| What it commits | Only what you confirm, one phase per commit, as a PR: a root `AGENTS.md` and links to it from every agent's instruction file, fixes to the project's own skills, harness settings and hooks, contributor docs |
| Which repos | The one repo, adopted or not; it proposes adoption as one of its phases, and adoption still needs the maintainers' explicit yes |
| What a teammate sees | A repository their agent understands, with any agent, whether or not they use Magpie |
| When to run it again | Any time: a later run re-checks what an earlier one prepared, fixes what has drifted and improves what is already there |

Run it after installing, before or after adopting; the three steps are
independent.

None of the three is an install method. Installing is what the
[quick start](../quick-start.md) walks you through; these are what you then do
with it. Follow it either way — [adoption](../setup/team-adoption.md) is a
later, separate act by the repo's maintainers, and nothing in the quick start
requires it.
