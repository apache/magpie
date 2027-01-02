<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Apache Magpie](#apache-magpie)
  - [See it in action](#see-it-in-action)
  - [Install](#install)
  - [Adopt it, and prepare your repository for agents](#adopt-it-and-prepare-your-repository-for-agents)
  - [Usage](#usage)
  - [Update / maintain](#update--maintain)
  - [Skill families](#skill-families)
    - [External skill sources](#external-skill-sources)
  - [Acknowledgements](#acknowledgements)
  - [Cross-references](#cross-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/legal/release-policy.html -->

# Apache Magpie

[![Magpie](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/apache/magpie/main/assets/badge.json)](https://magpie.apache.org/)

**Adopt a Magpie.** Magpie is a curated set of skills for the AI agent you
already use — Claude Code, Codex, Antigravity, Copilot and others — that take
on the repetitive parts of running an open-source project: triaging issues and
pull requests, reviewing code, mentoring contributors, drafting fixes, and
handling security reports end to end.

**Three things make it different from a folder of prompts:**

- **Nothing is sent in your name.** Every comment, email, label and PR is
  *drafted* by the agent and posted by a person. There is no autonomous mode.
- **The agent is confined before it reads anything real.** A filesystem and
  network sandbox, a credential-stripped environment, and a deterministic
  guard that inspects each shell command *before* it runs and denies the ones
  that break a hard rule — not a prompt asking it nicely.
- **It is an Apache project, not a product.** Apache-2.0, vendor-neutral
  across agents, no account and no service in the middle. Telemetry is opt-in
  per project and off by default — install it and never run a skill, and it
  generates no outbound traffic at all.

Magpie is currently in development for ASF projects + Python Core team
friendlies. Testers welcome!

## See it in action

One security report, start to finish — installed from the marketplace, the
agent sandboxed and guarded, then the report imported, triaged against the
project's history, fixed, and published as a CVE:

![Installing Magpie from the marketplace, running the secure-agent and privacy setup, then importing two security reports, triaging one as a high-severity path traversal and the other as not a vulnerability, drafting the fix as a scrubbed public PR, and publishing the CVE](assets/quickstart/demo.svg)

*Illustrative — a written transcript, rendered deterministically, not a
recording.* The [**interactive version**](https://magpie.apache.org/#see-it-in-action)
on the project site steps through the same story with the full output of each
command.

> [!IMPORTANT]
> The motivation, scope, and design commitments behind this work
> live in [`MISSION.md`](MISSION.md) — the founding mission of the
> Apache Magpie Top-Level Project, originally filed as its
> establishment proposal. Read that for the *why*; this README is
> the *how* once you've decided to install.

## Install

**Start here → [Quick start](docs/quick-start.md)** — a handful of commands,
in the agent you already use. Nothing is written to your repository.

```text
/plugin marketplace add apache/magpie@stable         # Claude Code
/plugin install magpie-setup@apache-magpie           # install this one first
/plugin install magpie-vetted-ops@apache-magpie      # always: the skills run on it
/plugin install magpie-agent-guard@apache-magpie     # the baseline:
/plugin install magpie-utilities@apache-magpie       #   take all four
/plugin install magpie-pr-management@apache-magpie   # + the families you need
/plugin install magpie-security-tools@apache-magpie  # + the framework tools the families run
```

`@stable` follows the latest voted release, and is the recommended choice.
Use `@main` in its place for the development version:

```text
/plugin marketplace add apache/magpie@main
```

The `stable` branch starts with release `0.9.0`; until that is out, `@main` is the one that works.
You can also stay on one release line (`@v0`, `@v0-9`) or one exact release (`@0.9.0`):
see [all the refs you can install from](docs/setup/marketplace.md#stable-and-development-channels).

Those first four plugins are the **baseline** — and the same set a project commits as
its floor when it adopts Magpie, so taking them is taking what a project would
recommend to every contributor. After that, install **one plugin per family you
actually want**: every installed skill costs context on every turn, used or
not (~0.2–2.0k tokens a family), so there is deliberately no
install-everything plugin.

Once `magpie-setup` is in, you never type these again — ask in plain language
(*"install the Magpie families for PR review"*) and the setup skill runs the
installs for you.

Codex, VS Code / Copilot, Antigravity, Pi and Goose are short too — the
[quick start](docs/quick-start.md) has each of them, plus what to run next to put
the agent in its sandbox. Nothing is committed to your repository.

**Fallback — the pinned snapshot install.** Use it when a marketplace is not
an option or not enough: your agent has no plugin mechanism, you need the
signed ASF source release rather than a git clone, or the project wants every
contributor and CI job pinned to one committed version with drift detection.

1. [Download / pin a release](https://magpie.apache.org/downloads/)
2. Set up the symlinks and git-ignores — see
   [`docs/setup/install-recipes.md`](docs/quick-start/other-install-methods.md)
3. Ask your agent to complete the install: `/magpie-setup`

Use one or the other on a machine: the snapshot replaces the marketplace install.

## Adopt it, and prepare your repository for agents

Installing is all one person needs.
Two further steps are for a repository's maintainers, and they are independent of each other:

- **Adopt Magpie** (`/magpie-setup:setup adopt`): commit a recommended floor of plugins that everyone who clones the repository picks up.
- **Prepare the repository for agentic contributions** (`/magpie-utilities:prepare-for-agents`): one walkthrough that leaves the repository ready for contributors who work with an agent, whichever agent they use and whether or not they use Magpie.
  It scores what is there, then proposes each change for you to confirm: a root `AGENTS.md` that every agent's instruction file points at, the project's own skills brought under budget and deduplicated, the right Magpie families, harness settings and local hooks, and contributor docs that say how AI-assisted work is disclosed and reviewed.
  Run it again later to re-check and improve a repository it already prepared.

[Installation or Adoption?](docs/quick-start/two-ways.md) compares the three.

## Usage

Magpie is used by interacting with your AI agents. You'll use plain-language
prompts like

> review PR #5193

or

> triage the latest security reports

or skill calls starting with a slash, like

> /magpie-repo-health:dependency-vulnerability-audit

(the family-plugin form, assuming the recommended marketplace install above —
see [Skill names differ by install method](docs/setup/marketplace.md#skill-names-differ-by-install-method)
if you're on the pinned-snapshot fallback instead).

## Update / maintain

**Upgrading is one command on every install:** say *"upgrade magpie"*, or run `/magpie-setup:upgrade` on the marketplace install.
It moves to the new version when it has to, then checks this machine and this project and applies the fixes you approve.
After Magpie changes, every skill asks whether to upgrade until you have.
Each agent's spelling and update command: [Upgrading Magpie](docs/setup/marketplace.md#upgrading-magpie).

**Marketplace install** (the recommended path above):

- `/plugin marketplace update apache-magpie`, in a session, refreshes the marketplace
  and updates the plugins you installed from it; restart the agent to load them.
  In a terminal, `claude plugin marketplace update` refreshes the listing only:
  follow it with `claude plugin update <plugin>@apache-magpie`.
  Auto-update does the same in the background once enabled.
- Reconciliation needs no extra step.
  Each skill checks itself on its first run after an upgrade and proposes any fixes your configuration or overrides need.
  To check the whole project at once, run `/magpie-setup:setup reconcile`.
  See [Reconciliation when a skill first runs after an upgrade](docs/setup/marketplace.md#reconciliation-when-a-skill-first-runs-after-an-upgrade).
- If you use the secure agent setup, the same pre-flight proposes
  `/magpie-setup:isolated-setup-update` after an upgrade that changed its files, and weekly otherwise.
  Run it directly to check now.
  See [Automatic reminders from the pre-flight](docs/setup/secure-agent-setup.md#automatic-reminders-from-the-pre-flight).
- Add or drop families by installing or uninstalling their plugin —
  there is no separate "pick families" step once you're on a
  marketplace install.

**Pinned-snapshot install** (the fallback):

- the `upgrade` skill (`magpie-setup-upgrade` on this install) — refresh the snapshot to the version the
  committed lock pins (it runs `/magpie-setup update`), reconcile any
  overrides against the new framework structure, then check and fix
  this machine and project.
- `/magpie-setup verify` — read-only health check (snapshot
  intact, symlinks live, `.gitignore` correct, etc.).
- `/magpie-setup:setup override <framework-skill>` — open or
  scaffold an override file for a framework skill.

## Skill families

The following skill families ship in the framework, all at `experimental` or
`stable`, and each skill declares its family in a `family:` frontmatter
key. On the recommended marketplace install, you choose families by which
per-family plugin(s) you install (see [Install](#install) above) — install
or uninstall a plugin at any time to add or drop a family. On the
pinned-snapshot fallback, `/magpie-setup` offers the **opt-in** families —
and the optional **MCP servers** (`ponymail`, `apache-projects`,
`gmail-plaintext`) — in a single install choice, and symlinks for the picked
families land in the skill directory. Either way, the two **always-on**
families (`setup`, `utilities`) are wired unconditionally and never prompted
for.

The **Modes** column maps each family to the MISSION agent-assistance
taxonomy — see [`docs/modes.md`](docs/modes.md) for what each mode
means and which modes are still proposed vs. shipping today.

| Family | Type | Modes | Purpose | Detail |
|---|---|---|---|---|
| [**Setup**](docs/setup/README.md) | always-on | (infra) | Isolated agent setup, framework install + maintenance, shared-config sync. The prerequisite — at minimum the `setup` skill itself runs out of this family. | [`docs/setup/`](docs/setup/) |
| [**Skill tools**](docs/utilities/README.md) | always-on | (meta) | Framework meta-skills for discovering, authoring, and maintaining skills, and reporting framework bugs. | [`docs/utilities/`](docs/utilities/README.md) |
| [**Security reports**](docs/security/README.md) | opt-in | Triage, Drafting | 16-step security-issue handling lifecycle — from `security@` import through CVE publication, including state sync — plus producing, verifying, and maintaining the project's own security model. Maintainer-only. | [`docs/security/`](docs/security/) |
| [**Pull requests**](docs/pr-management/README.md) | opt-in | Triage | Maintainer-facing PR-queue management — triage, stats, deep code review, stack review, express-lane merge, stale-sweep, reviewer routing, pre-first-PR checks, and getting your own PRs to merge. | [`docs/pr-management/`](docs/pr-management/README.md) |
| [**Issues**](docs/issue-management/README.md) | opt-in | Triage, Drafting | General-issue lifecycle: triage, reproduction, fix drafting, reassess, stale-sweep, deduplication, and backlog reporting. | [`docs/issue-management/`](docs/issue-management/README.md) |
| [**Releases**](docs/release-management/README.md) | opt-in | Triage, Drafting | 14-step ASF release lifecycle, planning issue, RC cut + sign, `[VOTE]` thread, tally, promote, `[ANNOUNCE]`, archive, audit log. Agent never holds the RM's signing key and never publishes the release. **Experimental**. | [`docs/release-management/`](docs/release-management/) |
| [**Repository health**](docs/repo-health/README.md) | opt-in | Triage | Repository health audits and fixes: obsolete runner labels, Actions workflow security, dependency vulnerabilities, dependency licence review, license/NOTICE compliance, flaky-test patterns, workflow runner-usage optimization, repository hardening and its file changes, plus fixes for audit findings. | [`docs/repo-health/`](docs/repo-health/) |
| [**Local code review**](docs/pairing/README.md) | opt-in | Pairing | Pair a change with a structured self-review or a multi-agent adversarial review before it lands. | [`docs/pairing/`](docs/pairing/README.md) |
| [**Mentoring**](docs/mentoring/README.md) | opt-in | Mentoring | Newcomer-facing mentoring — first-contact welcome, newcomer-issue explanations, study-PR discovery, and good-first-issue authoring + backlog curation. **Experimental**. | [`docs/mentoring/`](docs/mentoring/README.md) |
| [**Committer readiness and onboarding**](docs/contributor-growth/README.md) | opt-in | Triage, Mentoring | The path-to-committer track: activity sweeps, nomination briefs, contributor-sentiment signals, readiness tracking, threshold calibration, candidate screening, committer / post-vote onboarding, and contributor identity mapping across Slack, Discord, and social media. | [`docs/contributor-growth/`](docs/contributor-growth/README.md) |

### External skill sources

Skill families or individual skills can be pulled
from a **trusted external source** — a repo other than `apache/magpie` that
ships Magpie-shaped skills (with their evals and tests). Where a skill
directory would sit, a `skills/<name>/source.md` **redirect** names a
pinned, verified source the adopter has vouched for; `/magpie-setup` fetches
it into the gitignored snapshot and wires it in exactly like a framework
skill. Nothing is fetched unless the adopter commits the pin — see
[`docs/skill-sources/`](docs/skill-sources/README.md),
[`PRINCIPLES.md` §14](PRINCIPLES.md#14-one-easy-install-that-upgrades-and-reconciles-never-vendored-copies),
and [`RFC-AI-0006`](docs/rfcs/RFC-AI-0006.md).

## Acknowledgements

Apache Magpie was first developed and proven inside **Apache Airflow**, and was
maintained for a time as the `apache/airflow-steward` repository under the
Airflow PMC before being renamed and established as its own project. It also
incorporates early skill work contributed by way of the **Apache Groovy**
community. All of that code carries the same rightsholder — Copyright The Apache
Software Foundation, under the Apache License 2.0 — so it is not a third-party
inclusion; the required attribution lines from the originating projects' NOTICE
files are reproduced in [`NOTICE`](NOTICE).

## Cross-references

- [`MISSION.md`](MISSION.md) — founding mission of the established TLP: motivation, scope, design commitments, initial PMC composition target.
- [`docs/setup/agentic-overrides.md`](docs/setup/agentic-overrides.md) — the contract between adopters who write overrides and framework skills that read them.
- [`docs/prerequisites.md`](docs/quick-start/prerequisites.md) — what a maintainer needs installed before invoking any framework skill (Claude Code, Gmail MCP, GitHub auth, browser, `uv`, etc.).
- [`docs/source-release-contents.md`](docs/source-release-contents.md) — what ships in the signed `apache-magpie-<version>-source.zip` (and what is excluded), with the rationale for the repository-root metadata/config files it keeps.
- [`docs/release-management/manual-release-process.md`](docs/release-management/manual-release-process.md) — the concrete, as-executed runbook for cutting a Magpie release by hand on the current hybrid SVN-dist + ATR-vote backend (with the abstract per-backend runbooks and the 14-step lifecycle alongside it in [`docs/release-management/`](docs/release-management/README.md)).
- [`AGENTS.md`](AGENTS.md) — agent instructions, placeholder convention, framework conventions.
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — for framework contributors.
