<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Changelog](#changelog)
  - [0.9.0](#090)
    - [Upgrading from 0.1.0](#upgrading-from-010)
    - [Framework](#framework)
    - [Skill families](#skill-families)
  - [0.1.0](#010)
    - [Framework](#framework-1)
    - [Skill families](#skill-families-1)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Changelog

All notable changes to Apache Magpie are recorded here. This project
adheres to [Semantic Versioning](https://semver.org/).

## 0.9.0

The first release of the 0.9.x line.
The line gets its fixes from its own release branch, while `main` moves on to the next minor release.
`git log 0.1.0..0.9.0` lists every change.

### Upgrading from 0.1.0

- Magpie is now installed as plugins from a marketplace, one plugin per skill family.
  The pinned snapshot of 0.1.0 stays available for projects that need it, instead of the plugins and not next to them.
  Run `/magpie-setup:upgrade` after installing: it checks the machine and the project, and shows one plan to approve.
- Install, configure and adopt are separate steps.
  Installing changes only your machine, configuring writes files that are not committed,
  and adopting commits a small floor and the project's configuration for every contributor.
- In a project that adopted Magpie, each contributor installs the recommended plugins once per clone.
  Until then no Magpie skill is available there and the agent guard checks nothing;
  the [team adoption page](docs/setup/team-adoption.md#what-a-contributor-gets-on-clone) has the commands.
- The secure setup needs Claude Code 2.1.349 or newer.
- Skills reach the forge, the tracker and git through `vetted-ops`, whose policy each project approves.
- The privacy check approves by default only an entry that names Claude Code and nothing else.
  In 0.1.0 it approved any entry that contained "Claude Code".
  If yours also names another provider, such as "Claude Code on Bedrock",
  list it under *Approved third-party endpoints (opt-in)* in `privacy-llm.md`.
- Every generated CVE record needs a package URL for each affected entry.
  Set `product.purl_type`, or set it to `none` to opt out.
- Some skills have new names: `pr-management-mentor` is now `pr-management-thread-mentor`,
  `pr-management-quick-merge` is `pr-management-merge-candidates`,
  and `dependency-audit` is `dependency-vulnerability-audit`.

### Framework

- **Vetted operations** — a closed list of checked commands for GitHub, Jira, git and cloud reads,
  so that a skill can commit, push and open a pull request without leaving the sandbox.
- **Agent guard** — runs from the installed plugin, covers more agents,
  and reads more forms of a command line before it runs.
- **Secure setup** — sandbox settings that keep more credential files away from agents, a check of those settings,
  a container gateway for Docker and Podman, and a window that says when a hardware key waits for a touch.
- **Adversarial review** — a second review of a change by other models, before a skill opens a pull request.
- **Setup** — one command that upgrades everything, a welcome guide,
  and a skill that decides which models may see private data.
- **More agents** — guides for Codex, Antigravity, Cursor, Goose, GitHub Copilot, JetBrains Junie, Grok, Kiro, OpenCode, Pi,
  Microsoft Freehand, Aider and local models, next to Claude Code.
  How much each one supports differs; see the [harness guides](docs/adapters/harnesses/).
- **More forges and version control systems** — a Subversion backend, many more Bitbucket operations,
  and partial support for GitLab and Forgejo.
- **Claude Code panes and commands** — review findings, triage queues, sweeps and status, shown next to the conversation.
- **Smaller skills** — every skill body stays within the size that all supported agents load in full,
  and the live evaluation runs are recorded.

### Skill families

- **Security reports** — batch import and triage, GitHub advisories, CVE allocation through the Vulnogram API,
  trackers in a private Jira or in local files,
  and skills that prepare, verify and update a project's security model.
- **Pull requests** — review of a stack as one unit, dependency updates reviewed as a whole,
  and a skill that follows your own open pull requests until they are merged.
- **Issues** — panes for the stale sweep, duplicates and backlog statistics,
  and a runtime picked by the language of the reproducer.
- **Releases** — releases through Apache Trusted Releases from end to end, reproducible source archives,
  checks of JVM artefacts, and release branches with backports:
  one pull request brings every change of a release's milestone to its branch.
- **Repository health** — a hardening audit with a guided way to apply its results, for GitHub, AWS, Google Cloud and Azure.
  It also covers the release branches a project still builds, and checks an ASF project's actions against the ASF allowlist.
  A separate check shows what the workflows cost to run.
- **Mentoring** — pull requests worth studying for newcomers.
- **Committer readiness and onboarding** — candidate screening that shows data and does not rank people,
  identity mapping, and thresholds calibrated from past decisions.
- **Local code review** — a pane that shows the results of the review passes side by side.
- **Skill tools** — skills that shorten other skills and agent instructions, prepare a repository for agents,
  report framework bugs, and check the framework before a release.

## 0.1.0

First Apache Magpie release. Apache Magpie is a reusable, governance-
agnostic framework of agentic skills for maintaining open-source
projects — usable by ASF and non-ASF projects alike.

This initial release establishes the framework and its skill families:

### Framework

- Snapshot-based **adoption mechanism** (`magpie-setup`) so a project
  can adopt, upgrade, verify, and unadopt the framework from a pinned
  snapshot, with per-adopter and per-user configuration layers.
- **Agentic mode taxonomy** (Triage, Mentoring, Drafting, Pairing) and
  the state-change-boundary discipline every skill is held to
  (human-in-the-loop on every state change; the agent drafts, the human
  acts).
- **Trusted skill sources** — fetch, pin, and symlink skills from
  external trust-listed sources.

### Skill families

- **Security** — the security-issue lifecycle from intake through
  triage, CVE allocation, fix, and disclosure.
- **Release management** — the release lifecycle: planning, RC cut,
  verification, vote, promote, announce, archive, and audit, with both
  the `svnpubsub` and **Apache Trusted Releases (ATR)** distribution
  backends documented.
- **PR management** — triage, code review, quick-merge, and stats for a
  maintainer's pull-request queue.
- **Issue management** — triage, deduplication, reproduction, staleness
  sweeps, and backlog statistics.
- **Contributor & committer** — nomination briefs, activity sweeps,
  readiness tracking, and post-vote onboarding.
- **Audit** — CI-runner, dependency, license-compliance, and
  flaky-test audits.

See [`README.md`](README.md) and [`MISSION.md`](MISSION.md) for the
full scope, and [`docs/`](docs/) for the per-family documentation.
