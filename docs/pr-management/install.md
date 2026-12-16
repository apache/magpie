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

New to this family? Read the [one-minute welcome guide](../../plugins/magpie-setup/skills/setup/setup_preflight/guides/pr-management.md).

Install just this family — one plugin, 10 skills. Maintainer-facing PR-queue management.

Once you have [added the marketplace](../setup/marketplace-install.md):

```text
/plugin install magpie-pr-management@apache-magpie
```

New to Magpie? The [quick start](../quick-start.md) walks the whole path in
one place — install, the first `/magpie-setup:setup` run, and a recording of it
happening — plus the other agents and the secure-isolation setup to run next.

## Before the first run

<!-- BEGIN generated: skill-config (tools/dev/check-skill-config.py --fix) -->

![An animated `/magpie-setup:setup config` run for the pr-management family: the check failing, the values derived from the repository, one question for the rest, and personal files written](../../assets/quickstart/wizard/pr-management.svg)

*Illustrative — the real run derives more and asks better. What is true is
the shape: it runs itself, it writes only your personal layer, and it
stages nothing.*

Every skill here resolves project-specific values from the adopter's
[`<project-config>/`](../../plugins/magpie-setup/templates/) directory — which is
your personal layer first — `.apache-magpie-local/` (gitignored) in a
project that adopted Magpie, `<git-common-dir>/apache-magpie/` in one
that did not — then `.apache-magpie-overrides/` (committed, the project's).

**For yourself:** `/magpie-setup:setup config` scaffolds and fills these locally
(`/magpie-setup config` on a [pinned-snapshot install](../setup/marketplace.md#skill-names-differ-by-install-method)).
Nothing is staged, nothing is committed, and it works on a repository that
has never adopted Magpie.

**For the project:** [`/magpie-setup:setup adopt`](../setup/team-adoption.md)
commits them for every contributor, either scaffolded directly or promoted
from what you configured locally.

**Required.** Without these a skill would act on a guess, so it stops and
says which file is missing.

| File | What it carries | Read by |
|---|---|---|
| [`mentoring-config.md`](../../plugins/magpie-setup/templates/mentoring-config.md) | Tone knobs and hand-off protocol for the thread-level mentoring skill. | `thread-mentor` |
| [`pr-management-code-review-criteria.md`](../../plugins/magpie-setup/templates/pr-management-code-review-criteria.md) | List of project's review-criteria source files (repo-wide AGENTS.md, code-review docs, per-area AGENTS.md), security-model calibration doc, backport-branch pattern, section-anchor URLs. | `code-review`, `stack-review` |
| [`pr-management-config.md`](../../plugins/magpie-setup/templates/pr-management-config.md) | Committers team handle, area-label prefix, project-specific labels (`ready for maintainer review`, etc.), grace windows. | `merge-candidates`, `pr-stale-sweep`, `pr-triage`, `stats` |
| [`pr-management-quick-merge-config.md`](../../plugins/magpie-setup/templates/pr-management-quick-merge-config.md) | Thresholds, path globs, and the merge-command template for the express lane. | `merge-candidates` |
| [`pr-management-triage-comment-templates.md`](../../plugins/magpie-setup/templates/pr-management-triage-comment-templates.md) | Comment-body URLs (PR quality criteria, two-stage triage rationale), AI-attribution footer wording, project display name. | `pr-triage` |
| [`project.md`](../../plugins/magpie-setup/templates/project.md) | Project manifest. Identity, repositories, mailing lists, tools enabled, CVE tooling, GitHub project-board + issue-template field declarations. The single file every skill reads to resolve project-scoped references. | `code-review`, `merge-candidates`, `pr-stale-sweep`, `pr-triage`, `pre-first-pr-check`, `reviewer-routing`, `shepherd`, `stack-review`, `thread-mentor` |
| [`reviewer-roster.md`](../../plugins/magpie-setup/templates/reviewer-roster.md) | Who reviews what. | `reviewer-routing` |

**Optional.** Each has a documented fallback; absent, the skill still runs.

| File | What it carries | Read by |
|---|---|---|
| [`pr-management-triage-ci-check-map.md`](../../plugins/magpie-setup/templates/pr-management-triage-ci-check-map.md) | CI-check name pattern → category name + doc-URL mapping for the violations comment. | `pr-triage` |
| [`privacy-llm.md`](../../plugins/magpie-setup/templates/privacy-llm.md) | Which model tier may see which class of content, for projects routing foundation-private information away from third-party models. | `pr-triage`, `reviewer-routing` |
| [`release-trains.md`](../../plugins/magpie-setup/templates/release-trains.md) | Active release branches, release-manager attribution per cut, rotation rosters, security-team roster. | `reviewer-routing` |
| [`stale-sweep-config.md`](../../plugins/magpie-setup/templates/stale-sweep-config.md) | Grace windows and exemption labels for stale sweeps. Absent, the framework defaults apply. | `pr-stale-sweep` |

<!-- END generated: skill-config -->

<!-- BEGIN generated: companion-skills (tools/dev/check-companion-skills.py --fix) -->

## Works well with

Third-party packages, none of them required: this family works with none of
them installed, and Magpie neither bundles nor depends on any. They are named
because they are what a maintainer goes looking for next, and because the
answer differs by agent.

**[Code Review](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/code-review)** — Anthropic

Automated pull-request review through several specialised agents, scored by confidence.

*With this family:* pr-management-code-review walks a maintainer through reviewing one PR at a time and drafts the review they post. This is the other half — a broad automated pass whose findings that review can weigh.

Available on **Claude Code** only.

**[roborev](https://roborev.io)** — Kenn Software (community, MIT)

A local CLI and daemon that reviews every commit in the background with the coding agent you already use, and feeds the findings back for a fix-and-re-review loop before you push.

*With this family:* pr-management-code-review reviews other people's PRs; roborev reviews your own branch before it becomes one, so the PRs you open arrive with the mechanical findings already fixed.

Available on **Claude Code**, **OpenAI Codex CLI**, **VS Code / GitHub Copilot**, **Google Antigravity**, **Cursor**.

On Claude Code under Magpie's secure agent setup, roborev cannot read ~/.roborev/ and fails on every call; Step B of setup-isolated-setup-install wires the exclusion and the prompt that keep it safe outside the sandbox, and Step B.2 optionally lets its post-commit hook review the agent's own commits. Without Homebrew, see https://roborev.io/docs/installation/ for the other installers.

Install commands per agent are in
[**Companion skill packages**](../setup/companion-skills.md).

<!-- END generated: companion-skills -->

## Try these first

*Illustrative shapes, not real transcripts — your output will differ. Nothing
below sends, merges, or posts anything without you confirming it.*

**Check your branch before the first PR.**

```text
/magpie-pr-management:pre-first-pr-check
```

![A pre-first-pr-check run on a local branch: a checklist of five categories with one missing licence header blocking and one added binary file as a recommendation, and nothing opened, pushed or changed](../../assets/quickstart/families/pr-management/pre-first-pr-check.svg)

**Triage the whole queue.**

```text
/magpie-pr-management:pr-triage
```

![A triage run presenting its first group of PRs that share one action, mark ready, with keys to apply, walk, pull out or skip the group, and the groups still to come](../../assets/quickstart/families/pr-management/pr-triage.svg)

**Find the right reviewer.**

```text
/magpie-pr-management:reviewer-routing pr:1452
```

![A reviewer-routing run proposing a primary and a backup reviewer from the roster, each with the matched area, file history, CODEOWNERS paths and open-review load behind the score, and the gh command it leaves for you to run](../../assets/quickstart/families/pr-management/reviewer-routing.svg)

**Review a PR in depth.**

```text
/magpie-pr-management:code-review pr:1438
```

![A code-review run showing one PR's headline, two major findings and a minor one, a suggested request-changes disposition with keys to override it, and a draft review that waits for confirmation before posting](../../assets/quickstart/families/pr-management/code-review.svg)

**Review a stack of PRs as one change.**

```text
/magpie-pr-management:stack-review pr:1461
```

![A stack-review run on a three-layer stack: the verdict, an ordering finding and a wrong-layer finding, how much of each layer was read, the layers to hand to code-review, and one drafted comment that never approves](../../assets/quickstart/families/pr-management/stack-review.svg)

**Walk your own PRs to mergeable.**

```text
/magpie-pr-management:shepherd
```

![A shepherd run that checks main is green, picks one action for each of your three PRs, fixes a lint failure locally and asks before pushing, and hands other people's PRs to code-review without merging anything](../../assets/quickstart/families/pr-management/shepherd.svg)

**Clear the easy wins.**

```text
/magpie-pr-management:merge-candidates
```

![A merge-candidates run listing one docs PR ready to merge and one tests PR waiting for an approval, each with its gates and the merge command to run yourself, and keys to view the diff or approve one PR](../../assets/quickstart/families/pr-management/merge-candidates.svg)

**Sweep the stale PRs.**

```text
/magpie-pr-management:pr-stale-sweep
```

![A pr-stale-sweep run with its thresholds, a numbered table of two update requests and one close proposal with draft previews, two PRs left alone, and a prompt that posts nothing until you pick](../../assets/quickstart/families/pr-management/pr-stale-sweep.svg)

**Help a contributor who is missing context.**

```text
/magpie-pr-management:thread-mentor 1490
```

![A thread-mentor run on an issue with no maintainer reply: it picks the missing-repro intervention, shows the drafted teaching comment with its footer and a passed tone check, and asks before posting](../../assets/quickstart/families/pr-management/thread-mentor.svg)

**See where the queue is stuck.**

```text
/magpie-pr-management:stats
```

![A stats run: the summary line, a needs-attention health rating, three recommendations each with the command to paste, and an offer to publish the dashboard to a secret gist](../../assets/quickstart/families/pr-management/stats.svg)
