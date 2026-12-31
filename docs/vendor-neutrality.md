<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [How Magpie achieves vendor neutrality](#how-magpie-achieves-vendor-neutrality)
  - [Two questions that get conflated](#two-questions-that-get-conflated)
  - [The six axes of neutrality](#the-six-axes-of-neutrality)
  - [The mechanism: skills, tools, capabilities](#the-mechanism-skills-tools-capabilities)
    - [Skills target the abstraction, never a vendor's client](#skills-target-the-abstraction-never-a-vendors-client)
    - [Tools are the only place vendor-specific code lives](#tools-are-the-only-place-vendor-specific-code-lives)
    - [Capabilities are the contract between them](#capabilities-are-the-contract-between-them)
  - [Tool adapters](#tool-adapters)
  - [Organizations](#organizations)
  - [Authoring your own adapter](#authoring-your-own-adapter)
  - [How each axis is delivered](#how-each-axis-is-delivered)
    - [1. LLM backend](#1-llm-backend)
    - [2. Agentic harness](#2-agentic-harness)
    - [3. Forge and tracker](#3-forge-and-tracker)
    - [4. Communication channels](#4-communication-channels)
    - [5. Source control (VCS)](#5-source-control-vcs)
    - [6. Project governance](#6-project-governance)
  - [What keeps it neutral over time](#what-keeps-it-neutral-over-time)
  - [The contribution model — neutrality as an invitation](#the-contribution-model--neutrality-as-an-invitation)
  - [Status at a glance](#status-at-a-glance)
  - [Vendor-neutrality score](#vendor-neutrality-score)
    - [How the score is computed](#how-the-score-is-computed)
    - [What the number means](#what-the-number-means)
  - [What "vendor neutral" does and does not claim](#what-vendor-neutral-does-and-does-not-claim)
  - [See also](#see-also)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# How Magpie achieves vendor neutrality

Vendor neutrality is one of Magpie's non-negotiable design principles
([`PRINCIPLES.md` §10](../PRINCIPLES.md#10-vendor-neutrality-is-non-negotiable),
[§4](../PRINCIPLES.md#4-project-autonomy-is-the-structural-starting-point))
and a top-to-bottom mission commitment
([`MISSION.md` § Affordability and vendor neutrality](../MISSION.md#affordability-and-vendor-neutrality--the-public-good-commitment)).
Those documents state *that* the framework is vendor-neutral and *why*.
This page explains **how** — the architecture that delivers it, what is
neutral by construction today, and where the extension points are for
backends that do not yet have a reference implementation.

It is the answer to the recurring question *"is Magpie really vendor
neutral?"* The honest answer starts with a distinction.

## Two questions that get conflated

"Is X vendor neutral?" almost always collapses two very different
questions into one:

- **(a) Is the architecture vendor-neutral?** — i.e. can a new vendor
  be supported without rewriting the workflows, and does anything in
  the design privilege one vendor or lock the rest out?
- **(b) Is every possible vendor already implemented and tested
  today?** — i.e. does the box ship with a finished, hardened backend
  for every LLM, every forge, every tracker, every VCS in existence?

These have different answers, and only the first is a meaningful test
of neutrality:

- **(a) is 100% true and is the whole point of the skills + tools
  architecture below.** No workflow is written against a vendor; every
  vendor binding lives behind a capability contract that a contributor
  can implement without touching a single skill.
- **(b) is impossible *by definition* — for everyone.** No framework
  in this space ships a complete, tested implementation of every
  backend, because the set is open-ended and grows faster than anyone
  can implement it. If "vendor neutral" is defined as "has 100% of all
  possible vendor implementations," then no solution that has ever
  existed is vendor neutral, and the term means nothing.

So Magpie's claim is precise: **the architecture is vendor-neutral, a
range of backends already work end-to-end, nothing in the design
prevents adding more, and adding one is a contribution against a
documented contract — not a fork of the workflows.** That is what
"vendor neutral" means here, and it is the only definition that is both
achievable and useful.

## The six axes of neutrality

"Vendor" is not one thing. Magpie is neutral across six independent
axes, and a backend choice on one axis never constrains the others:

| Axis | The "vendor" | Neutral by… |
|---|---|---|
| **LLM backend** | Anthropic, OpenAI, Google, Bedrock, local Ollama/vLLM, a future ASF endpoint | Skills written against a model *contract* (capability floor), not a client; a privacy gate that keys on endpoint identity, not on who hosts it |
| **Agentic harness** | Claude Code, Codex, Cursor, Antigravity, Copilot, OpenCode, Kiro, Pi, … | Skills are [`AGENTS.md`](https://agents.md/)-standard markdown under a shared `.agents/skills/` home that every runtime reads |
| **Forge / tracker** | GitHub, GitLab, Gitea, Forgejo, Pagure, Bitbucket, Jira, Bugzilla | Per-interface **tools** behind capability contracts; many tools are pure adapter *specs* with pluggable backends |
| **Communication channels** | Mailing lists, GitHub Discussions, Discourse, Zulip, Matrix, IRC | Mail-archive / mail-source adapter contracts; chat and forum bridges as sibling tools |
| **Source control (VCS)** | Git, Mercurial, Subversion, Jujutsu, Fossil, Perforce, … | A single `VCSBackend` contract; skills call the abstract operation, the backend is detected from the working copy |
| **Project governance** | ASF PMC, foundation-hosted, single-vendor, informal maintainer group | Modes and thresholds are adopter config; non-ASF adopters are first-class ([`PRINCIPLES.md` §4](../PRINCIPLES.md#4-project-autonomy-is-the-structural-starting-point)) |

The rest of this page walks the mechanism that makes all six true,
then states exactly where each axis stands today.

## The mechanism: skills, tools, capabilities

Magpie's neutrality is not a promise bolted onto the side — it falls
out of a three-layer architecture. The same three layers explain the
[label taxonomy](labels-and-capabilities.md); here they are read as the
neutrality mechanism.

```text
  SKILLS  ── generic workflows, written in English, zero vendor names
    │  declare the capabilities they need
    ▼
  CAPABILITIES  ── the contract: "source-control", "CVE allocation",
    │             "mail archive read", "tracker write", …
    ▼
  TOOLS  ── the only layer that knows a vendor exists; one tool (or
            one adapter) per concrete backend, fulfilling a capability
```

### Skills target the abstraction, never a vendor's client

A skill is a step-by-step workflow in markdown. By
[`PRINCIPLES.md` §10](../PRINCIPLES.md#10-vendor-neutrality-is-non-negotiable),
**a skill hard-coded to one vendor or model family is broken, not
specialized.** Skills name *capabilities* they need ("read the mail
archive", "open a change for review", "allocate a CVE"), never a
vendor's API. A concrete name (`apache/airflow`, a real CVE ID, a
mailing-list address, `git push`) inside a skill is a refactor bug, not
a shortcut ([`PRINCIPLES.md` §13](../PRINCIPLES.md#13-the-framework-is-project-agnostic-concrete-names-live-in-adopter-config)).

This is also why the workflows are portable across *runtimes*: a skill
is plain English with a tool contract, which is exactly what the
[`AGENTS.md`](https://agents.md/) standard describes. It is not a
Claude artefact — it is a markdown file any capable agent can follow.

The framework is still finishing the migration of a few early skills
that inlined vendor calls; that cleanup is tracked openly (search the
repo's PRs for `agnostic`) and is a maintenance task, not an
architectural gap.

### Tools are the only place vendor-specific code lives

Everything that knows a specific vendor exists is a **tool** under
[`tools/`](../tools/). Two shapes:

- **Generic MCP tools** — reusable substrate (e.g. the Comdev
  `apache-projects` project-metadata MCP, a PonyMail MCP).
- **Specialised, discoverable tools** — non-MCP CLIs a workflow
  invokes for a unified interface (GitHub access, Jira access, Gmail
  OAuth, the VCS dispatcher).

Crucially, a large fraction of the tool layer is *deliberately split
into a contract plus interchangeable adapters*, so adding a vendor is
"write one adapter," not "patch the framework." Pure interface specs
with pluggable backends already include:

| Contract tool | What plugs in behind it |
|---|---|
| [`tools/agent-identity`](../tools/agent-identity/) | Organisation-provided identity adapters for individuals and their agent instances |
| [`tools/cve-tool`](../tools/cve-tool/) | CNA backends — Vulnogram, MITRE form, CVE.org direct, GHSA |
| [`tools/mail-archive`](../tools/mail-archive/) | PonyMail, Hyperkitty, Discourse, Google Groups, GitHub Discussions |
| [`tools/mail-source`](../tools/mail-source/) | mbox, IMAP, Gmail API ([`tools/gmail`](../tools/gmail/)), Mailman 3 |
| [`tools/forwarder-relay`](../tools/forwarder-relay/) | ASF Security relay, huntr.com, HackerOne triagers |
| [`tools/scan-format`](../tools/scan-format/) | security-scanner report formats (ASVS reference) |
| [`tools/security-model`](../tools/security-model/) | threat-model implementations: built-in (rubric by URL), Alpha-Omega `threat-model`; Threagile as a candidate |
| [`tools/vcs`](../tools/vcs/) | Git, Mercurial, Fossil, Subversion, Jujutsu (complete); Perforce (extension points) |
| [`tools/typed-decision`](../tools/typed-decision/) | TypeSafe Jev API (cloud), in-tree local provider (Ollama / llama.cpp / vLLM) |
| [`tools/people`](../tools/people/) | Forge / tracker accounts — GitHub (profile, collaborators, teams), Jira (profile lookup); GitLab, Forgejo, Bitbucket (extension points) |
| [`tools/tracker`](../tools/tracker/) | Tracker activity queries — GitHub and Jira, both through [`tools/contributor-metrics`](../tools/contributor-metrics/) backends; GitLab, Forgejo, Bitbucket (extension points) |

The security-team surface follows the same pattern: CNA backends live
behind [`tools/cve-tool`](../tools/cve-tool/) (the ASF Vulnogram adapter
[`tools/cve-tool-vulnogram`](../tools/cve-tool-vulnogram/) is the landed
reference), inbound report relays behind
[`tools/forwarder-relay`](../tools/forwarder-relay/), scanner formats
behind [`tools/scan-format`](../tools/scan-format/).
OSV.dev ([`tools/osv`](../tools/osv/)) and the GitHub Advisory Database ([`tools/ghsa`](../tools/ghsa/)) implement `contract:security-cross-ref`.
Similarly, structured low-latency decisions sit behind the
`contract:typed-decision` contract ([`tools/typed-decision`](../tools/typed-decision/)),
with TypeSafe's Jev API as the initial reference backend; a local
OpenAI-compatible provider supports llama.cpp, Ollama, or vLLM as a second
option for cross-vendor choice.

The distinction Magpie enforces: **vendor-specific *integrations* are
expected and welcome; vendor-specific *workflows* are forbidden.** A
GitHub tool is fine. A skill that only works because it assumes GitHub
is a bug.

### Capabilities are the contract between them

A **capability** is what a tool exposes to a skill — the stable verb a
workflow depends on, independent of which vendor fulfils it. Every
skill declares the capabilities it needs in its frontmatter; every tool
declares the capabilities it provides in its README. The
[capability taxonomy](labels-and-capabilities.md) is the canonical map
of which skill needs what and which tool provides it.

Because the skill ↔ tool coupling is the capability and nothing else,
swapping a backend is a config change, never a code change to the
workflow. An adopter picks, under *Tools enabled*, which tool fulfils a
capability; the same skill code runs on top.

## Tool adapters

The contract-plus-backend split above has a name. A **tool adapter** is
the unit that fulfils a capability for **one concrete backend**. A
capability *contract* — `tools/<contract>/`, a pure interface spec —
defines the verbs a workflow needs; a **tool adapter** implements that
contract for one vendor:

| Capability contract | Reference adapter(s) | Other backends (extension points) |
|---|---|---|
| [`tools/agent-identity`](../tools/agent-identity/) | None by default | An organisation can bind its identity provider through a local adapter |
| [`tools/cve-tool`](../tools/cve-tool/) | [`tools/cve-tool-vulnogram`](../tools/cve-tool-vulnogram/) (ASF) | MITRE form, CVE.org direct, GHSA |
| [`tools/mail-archive`](../tools/mail-archive/) | [`tools/ponymail`](../tools/ponymail/) (ASF), [`tools/mail-archive-github-discussions`](../tools/mail-archive-github-discussions/) (all five verbs), [`tools/discourse`](../tools/discourse/) (`partial`, not a complete/selectable backend) | Hyperkitty, remaining Discourse coverage [#307](https://github.com/apache/magpie/issues/307), Google Groups |
| [`tools/mail-source`](../tools/mail-source/) | mbox, IMAP, Gmail API ([`tools/gmail`](../tools/gmail/)), Mailman 3 ([`tools/mail-source/mailman3`](../tools/mail-source/mailman3/)) | — |
| [`tools/forwarder-relay`](../tools/forwarder-relay/) | ASF-security ([`tools/gmail/asf-relay.md`](../tools/gmail/asf-relay.md)) | huntr.com, HackerOne |
| [`tools/scan-format`](../tools/scan-format/) | ASVS | other scanner formats |
| [`tools/security-model`](../tools/security-model/) | [`tools/security-model-built-in`](../tools/security-model-built-in/) (rubric by URL), [`tools/security-model-alpha-omega`](../tools/security-model-alpha-omega/) | Threagile (partial, pending its 1.0.0); pytm and OWASP Threat Dragon as `export` targets |
| [`tools/vcs`](../tools/vcs/) | Git | Mercurial, Subversion, … |
| [`tools/typed-decision`](../tools/typed-decision/) | TypeSafe Jev API, in-tree local provider (Ollama / llama.cpp / vLLM) ([#1431](https://github.com/apache/magpie/issues/1431)) | — |
| [`tools/people`](../tools/people/) | [`tools/github`](../tools/github/operations.md#people) (every verb), [`tools/jira`](../tools/jira/README.md#people-and-contributor-activity-reads) (profile lookup) | GitLab, Forgejo, Bitbucket |
| [`tools/tracker`](../tools/tracker/) | [`tools/github`](../tools/github/operations.md#contributor-activity-read-only), [`tools/jira`](../tools/jira/README.md#people-and-contributor-activity-reads) | GitLab, Forgejo, Bitbucket |

A project selects an adapter per capability in its config
(`cve_authority.tool: vulnogram`, `archive_system.kind: ponymail`,
`forwarders.enabled: [asf-security]`); **skill bodies never branch on the
choice.** Tool adapters are exactly where vendor specificity is allowed
to live — and the reason adding a vendor is "write one adapter," not a
fork of the workflows.

## Organizations

Most adapter selections are identical for every project under one
governing organization: every ASF project allocates CVEs through the same
Vulnogram, reads the same `lists.apache.org` archive, and gates on PMC
membership. An **organization**
([`organizations/<org>/`](../organizations/)) groups those shared
defaults — the **governance vocabulary** (what the governing body is
called, how contributors are admitted, the lifecycle stages) plus the
**capability→adapter bundle and infrastructure values** — so they live
once instead of in every project.

A project names its organization (`organization: ASF`) and inherits the
rest; resolution is `project.md → organizations/<org>/ → framework
default`, first hit wins. The reference organization is
[`organizations/ASF/`](../organizations/ASF/);
[`organizations/independent/`](../organizations/independent/) is the
no-formal-organization baseline. This is what lets the *same skill* run
unchanged for an ASF project and a non-ASF one — the **organization**,
not the skill, carries the difference. See
[`organizations/README.md`](../organizations/README.md).

## Authoring your own adapter

Neutrality is only real if adopters can extend it. When Magpie ships no
adapter for your backend — a forge, a CNA, a chat system, or a whole
organization profile — you author one, and you have two supported paths:

- **Contribute it to Magpie.** Scaffold the adapter against the
  capability contract (or copy
  [`organizations/_template/`](../organizations/_template/) for an
  organization) and open a PR. Accepted adapters ship under
  Apache-2.0 like the rest of the framework
  ([`PRINCIPLES.md` §18](../PRINCIPLES.md#18-contributions-land-under-apache-license-20)),
  so every other adopter on that backend reuses your work. The
  [`write-skill`](../plugins/magpie-utilities/skills/write-skill/SKILL.md) flow and
  [`CONTRIBUTING.md`](../CONTRIBUTING.md) walk you through the conventions
  (a `**Capability:**` line, a `## Prerequisites` section, an eval); the
  step-by-step how-to is [`docs/adapters/authoring.md`](adapters/authoring.md).
- **Link to an adapter defined elsewhere.** You do not have to upstream
  it. Keep the adapter in your own repository and point your project or
  organization config at it. The framework curates a
  [discovery index](adapters/registry.md) of in-tree and
  community-maintained adapters — but, per
  [`PRINCIPLES.md` §14](../PRINCIPLES.md#14-one-easy-install-that-upgrades-and-reconciles-never-vendored-copies),
  the adapter index is **for discovery, never for installation**: nothing is
  auto-fetched, and you wire an external adapter in deliberately, exactly
  as you would a built-in one. (Trusted external *skill* sources are the
  one installable exception §14 carves out — pinned, verified, and
  adopter-vouched; see [`docs/skill-sources/`](skill-sources/README.md).)

Either way the skills stay agnostic: they target the capability, and your
adapter — wherever it lives — supplies the backend. The same three homes
(in-tree, your adopter repo, an external repo) apply to skills and whole
organizations too — see [`docs/extending.md`](extending.md) for the full
extension model (by project, organization, or individual).

## How each axis is delivered

### 1. LLM backend

Skills are written against a declared **capability floor** (context
window, tool use, vision, sustained reasoning) — never against a
provider's SDK. Any backend that meets the floor is a valid backend,
and the floor itself must be justified and minimised so it cannot
become a vendor lock-in by proxy
([`PRINCIPLES.md` §10](../PRINCIPLES.md#10-vendor-neutrality-is-non-negotiable)).

The privacy-aware routing layer is the concrete proof: it ships
end-to-end recipes for six LLM-stack variants and keys approval on the
*endpoint's identity*, not on who hosts it
([`docs/setup/privacy-llm.md`](setup/privacy-llm.md),
[RFC-AI-0003](rfcs/RFC-AI-0003.md)):

1. Claude Code only (default)
2. Local Ollama
3. Local vLLM
4. Apache-hosted endpoint (`*.apache.org`, default-approved)
5. AWS Bedrock (region-bounded, opt-in)
6. Direct Anthropic API (opt-in)

Affordability is part of neutrality, not separate from it: **every
release ships at least one configuration that runs end-to-end on a
single developer machine** (variants 2 and 3), even if individual
skills run at reduced quality there. A maintainer for whom a frontier
subscription is out of reach still gets the full skill catalogue.

### 2. Agentic harness

Magpie skills are not a Claude Code feature. They are
[`AGENTS.md`](https://agents.md/)-standard markdown, installed under a
single canonical home — `.agents/skills/` — which is the path shared by
Codex, Cursor, Antigravity, Copilot and others, with thin relay symlinks
giving every other agent directory (`.claude/skills/`,
`.github/skills/`, …) a pointer to the same entry
([`README.md` § snapshot + override](../README.md)). Users already run
Magpie under several different agentic CLIs. Codex now has a
[first-class adapter](adapters/harnesses/codex.md) (experimental); adding another
runtime is a [`family:tools`](labels-and-capabilities.md#1-family--subject)
contribution, not a re-architecture.
Antigravity, the successor to Gemini CLI, also has an [experimental agent harness integration](adapters/harnesses/antigravity.md) that reads Magpie's canonical `.agents/skills/` tree.
Its guide covers the user-scope setup, permission rules, verification, and [known limitations](adapters/harnesses/antigravity.md#known-limitations), including the remaining sandbox parity gaps.
Pi has an [experimental agent harness integration](adapters/harnesses/pi.md) too: Pi reads the same `.agents/skills/` tree, and Magpie's per-user Pi package supplies the action guard, permission rules and OS sandbox that Pi does not ship itself.
Cursor reads Magpie's canonical `.agents/skills/` tree and supports per-action
confirmation in Composer and the `cursor-agent` CLI; see the
[Cursor harness guide](adapters/harnesses/cursor.md).
Local LLMs (Ollama, llama.cpp, vLLM) serve open-weight models via
OpenAI-compatible endpoints with calibrated capability floors; see the
[Local LLM harness guide](adapters/harnesses/local-llm.md).
Goose has an [experimental agent harness integration](adapters/harnesses/goose.md) as well:
a per-user plugin install adds the skills and Magpie's guard hook, and
`agent-iso goose` runs the whole Goose process in sandbox-runtime, in approve mode.
Aider is an open-source terminal pair programming CLI with per-action confirmation,
multi-model routing, and local LLM support; see the
[Aider harness guide](adapters/harnesses/aider.md).
GitHub Copilot operates across a standalone terminal agent (`copilot`) and server-side Coding Agents with
Draft PR review gating; see the
[GitHub Copilot harness guide](adapters/harnesses/copilot.md).
The remaining extension points are
already open, labelled `good first issue`:
[Amazon Q](https://github.com/apache/magpie/issues/320),
[OpenHands](https://github.com/apache/magpie/issues/322).
The step-by-step wiring recipe for any new runtime is
[`docs/adapters/add-a-harness.md`](adapters/add-a-harness.md).
Harness-specific optimizations (such as Claude Code mods) are permitted only as strictly additive enhancements that leave every skill 100% portable on all other runtimes ([`docs/when-to-use-mods.md`](when-to-use-mods.md)).

### 3. Forge and tracker

Forge and tracker access is mediated entirely by the tool layer:
[`tools/github`](../tools/github/) and [`tools/jira`](../tools/jira/)
are substrate today, and the contract-plus-adapter tools above
(`mail-archive`, `mail-source`, `forwarder-relay`, `cve-tool`,
`scan-format`) already abstract the surfaces where more than one vendor
exists. Skills speak to the capability, so a forge/tracker backend plugs
in at the tool layer without the workflows knowing which forge answered
— the recipe is documented in
[`tools/github/tool.md` § When to replace this tool](../tools/github/tool.md#when-to-replace-this-tool-with-another)
(create a sibling `tools/<name>/` with the same capability files;
declare it under *Tools enabled*; no skill changes).

The forge/tracker extension points are open, labelled `good first
issue`, not hypothetical:
[GitLab](https://github.com/apache/magpie/issues/305) (initial
[`tools/gitlab`](../tools/gitlab/) `partial-read-only` bridge;
full write and mutation coverage tracked there),
[Codeberg / Gitea / Forgejo](https://github.com/apache/magpie/issues/310),
[Pagure](https://github.com/apache/magpie/issues/312) (Fedora /
`pagure.io`),
[Bitbucket](https://github.com/apache/magpie/issues/606)
([`tools/bitbucket`](../tools/bitbucket/) `partial` bridge with
read coverage and narrowly scoped Cloud/Data Center pull-request writes;
deeper Jira pairing and complete change-request coverage remain tracked
there), and
[SourceHut](https://github.com/apache/magpie/issues/607) (email-patch
review). Tracker-only surfaces are tracked the same way — e.g.
[Bugzilla](https://github.com/apache/magpie/issues/302) — alongside the
existing [`tools/jira`](../tools/jira/) bridge. The
tracker capability and the source-control capability are *separable*: a
project can pair, say, GitHub issues with a Subversion working copy, or
a Bitbucket forge over Git, because each is a distinct contract.
The contributor-growth skills exercise exactly that split: they read authored
changes and reviews from the code host (`contract:change-request`) and issue
activity from the tracker ([`tools/tracker`](../tools/tracker/)), so a project
that reviews on GitHub and files issues in Jira is measured end to end — the
counting engine [`tools/contributor-metrics`](../tools/contributor-metrics/)
selects a `github` or `jira` backend per side. Account profiles, repository
collaborators and team membership sit behind
[`tools/people`](../tools/people/) (`contract:people`).

### 4. Communication channels

Project conversation does not all live on the forge. The intake and
mentoring skills read mailing-list archives, and a project may run its
discussion on a forum or chat system instead of (or alongside) a list.
Both surfaces sit behind adapter contracts:

- [`tools/mail-archive`](../tools/mail-archive/) — public archive reads
  across PonyMail, Hyperkitty, Discourse, Google Groups, GitHub
  Discussions.
- [`tools/mail-source`](../tools/mail-source/) — raw mail ingestion
  across mbox, IMAP, Mailman 3.

The open extension points are labelled `good first issue`:
mail-source backends —
[mbox](https://github.com/apache/magpie/issues/304),
[IMAP](https://github.com/apache/magpie/issues/303);
and chat / forum bridges —
[Discourse](https://github.com/apache/magpie/issues/307),
[Zulip](https://github.com/apache/magpie/issues/308),
[Matrix / Element](https://github.com/apache/magpie/issues/309). A
project on IRC, Slack, or any other channel plugs in the same way — a
sibling tool fulfilling the read capability the mentoring / intake
skills declare, with no skill change.

### 5. Source control (VCS)

The newest axis to be abstracted, and a good worked example of the
mechanism. Earlier, dev-loop skills inlined `git …` calls. Two changes
fixed that:

- A **capability contract** — [`tools/github/source-control.md`](../tools/github/source-control.md)
  defines the abstract operations skills are allowed to assume (branch,
  stage, commit, diff, log, fetch, push, working-tree reset), and every
  git-using skill was pointed at it.
- A **backend-dispatching implementation** — [`tools/vcs`](../tools/vcs/)
  (`magpie-vcs`) runs the *abstract* operation and detects the active
  backend from the working copy.

Today: **Git, Mercurial, Fossil, Subversion, and Jujutsu are complete**.
The Subversion binding ([#602](https://github.com/apache/magpie/issues/602))
maps the operations onto SVN's centralized model: `commit` writes to the
server, `fetch` has nothing to sync, and `push` is refused; the Jujutsu
binding ([#603](https://github.com/apache/magpie/issues/603)) maps branches
onto bookmarks and, as Jujutsu has no staging area, remembers the staged
paths for the next `commit`. Adding a
backend means writing one concrete `VCSBackend` subclass and registering
it — detection, dispatch, the CLI, and every skill that calls
`magpie-vcs` pick it up automatically. Nothing else changes.

The **ASF SVN** surface goes beyond the generic VCS binding: the
[`tools/asf-svn/`](../tools/asf-svn/) adapter packages the SVN
source-control binding together with ASF-specific capabilities that no
other tool covers — `dist.apache.org` release staging/promotion/pruning
and ASF committer/PMC authorization resolution. This means even a
GitHub-hosted ASF project that uses Git for source control needs
`tools/asf-svn` to steward its release flow through `dist.apache.org`.

A tracking issue exists, labelled `good first issue`, for the remaining
system:
[Perforce](https://github.com/apache/magpie/issues/605) — so the
extension points are public and labelled, not hypothetical. (The
Bitbucket and SourceHut forges, which carry their own VCS surfaces, are tracked
under the forge axis above.)

### 6. Project governance

Vendor neutrality extends to *how a project is run*, not just to its
tooling. Each adopting project picks which modes run and how much
automation fits its culture, whatever its governance — ASF PMC,
foundation-hosted, single-vendor, or an informal maintainer group. The
framework offers a range, never mandates a level, and **non-ASF
adopters are first-class adopters, not a compatibility afterthought**
([`PRINCIPLES.md` §4](../PRINCIPLES.md#4-project-autonomy-is-the-structural-starting-point)).

## What keeps it neutral over time

Neutrality is enforced, not just intended:

- **No vendor-specific workflows, ever.** A skill that only works
  against one vendor is blockable on principle grounds
  ([`PRINCIPLES.md` §10](../PRINCIPLES.md#10-vendor-neutrality-is-non-negotiable))
  — any committer may block it and the block holds until it complies.
- **Capability floors are justified and minimised** so the floor does
  not become a back-door lock-in.
- **Eval is a release-blocking discipline**
  ([`PRINCIPLES.md` §9](../PRINCIPLES.md#9-eval-is-a-release-blocking-discipline)).
  Skill behaviour is graded against eval cases, including the
  abstraction layer it targets, so a regression toward a vendor-coupled
  shortcut is caught before release.
- **Ongoing "agnostic" cleanup** of any early skill that inlined a
  vendor call is tracked in the open as normal maintenance.

## The contribution model — neutrality as an invitation

The final piece is structural, and it is deliberately the ASF model:
the framework's job is not to implement *every* backend — it is to
provide a vendor-neutral architecture plus working reference
implementations, and to make filling a gap an easy contribution.

- Each skill lists the capabilities it needs; each capability has a
  documented contract. A contributor who wants their backend supported
  implements **one adapter** against that contract — they never touch
  the workflows.
- The [`write-skill`](../plugins/magpie-utilities/skills/write-skill/SKILL.md) meta-skill and
  the contributor guidelines walk a newcomer through authoring a new
  tool or skill against the contracts.
- The built-in [eval harness](../tools/skill-evals/) lets a contributor
  test their backend the same way the core team tests theirs.
- With any capable agentic harness, the practical path to a new backend
  is a conversation: point an agent at the tracking issue
  ("implement the SVN source-control backend") and iterate, test, and
  submit. Every tool and skill in Magpie was authored this way.

Where the core team spends its own effort is a Pareto call, surfaced on
the dev list and backed by usage data: jump-start the high-usage
backends, leave the long tail to contributors who need them. That is
not a neutrality gap — it is how an open-source framework scales
coverage without pretending one team can implement an open-ended set.

## Status at a glance

| Axis | Architecture neutral? | Reference backends working today | Extension points |
|---|---|---|---|
| LLM backend | ✅ by construction | Claude Code, Ollama, vLLM, Apache-hosted, Bedrock, direct Anthropic | Any endpoint meeting the capability floor + privacy gate |
| Agentic harness | ✅ by construction (`AGENTS.md` standard) | Claude Code; OpenCode; [Codex adapter](adapters/harnesses/codex.md) (experimental); [Antigravity adapter](adapters/harnesses/antigravity.md) (experimental); [Pi adapter](adapters/harnesses/pi.md) (experimental); [Goose adapter](adapters/harnesses/goose.md) (experimental); community use under Cursor, Copilot, Kiro | Remaining runtime adapters [#314–#322](https://github.com/apache/magpie/issues?q=is%3Aissue+state%3Aopen+adapter+in%3Atitle) |
| Forge / tracker | ✅ by construction | GitHub, Jira, SourceHut; Bitbucket and GitLab `partial-read-only` foundations excluded from complete-backend counts; CVE/scan/relay via adapter contracts | Forgejo/Gitea [#310](https://github.com/apache/magpie/issues/310), Pagure [#312](https://github.com/apache/magpie/issues/312), full Bitbucket tracker/change-request/Jira coverage [#606](https://github.com/apache/magpie/issues/606), GitLab [#305](https://github.com/apache/magpie/issues/305), Bugzilla [#302](https://github.com/apache/magpie/issues/302) |
| Communication channels | ✅ by construction | PonyMail / mail-archive reads; public GitHub Discussions archive ([`tools/mail-archive-github-discussions`](../tools/mail-archive-github-discussions/), all five verbs); Mailman 3 / Hyperkitty public-archive reads ([`tools/mail-source/mailman3`](../tools/mail-source/mailman3/)); Discourse topic reads, category activity lists and full-text search ([`tools/discourse`](../tools/discourse/), `partial`) | mbox [#304](https://github.com/apache/magpie/issues/304), IMAP [#303](https://github.com/apache/magpie/issues/303); Discourse [#307](https://github.com/apache/magpie/issues/307), Zulip [#308](https://github.com/apache/magpie/issues/309), Matrix [#309](https://github.com/apache/magpie/issues/309) |
| Source control (VCS) | ✅ by construction | **Git**, **Mercurial**, **Fossil**, **Subversion**, **Jujutsu** (complete, [`tools/vcs`](../tools/vcs/)); ASF SVN surface ([`tools/asf-svn`](../tools/asf-svn/): source control + dist.apache.org + authorization) | Perforce [\#605](https://github.com/apache/magpie/issues/605) (tracked) |
| Project governance | ✅ by construction | ASF + non-ASF adopter profiles | Adopter config (modes, thresholds) |

✅ "by construction" means the workflows carry no vendor assumption;
adding a backend is an adapter against a documented contract, not a
change to any skill.

## Vendor-neutrality score

The six axes above are the *narrative*. This section is the
*measurement* — a deterministic score computed straight from repository
metadata by
[`tools/vendor-neutrality-score`](../tools/vendor-neutrality-score/), so
the number is reproducible from the source tree and cannot quietly drift
from the code.

### How the score is computed

Neutrality is measured per **capability contract** — the `contract:*`
verbs a skill depends on. Substrate tools (Magpie's own machinery:
sandboxing, analytics, framework-dev) are excluded, because they are not
a vendor choice.

Every contract tool declares three fields in its README: `**Capability:**`
(the contract it fulfils), `**Kind:**` (`interface` for a pure spec,
`implementation` for a concrete backend), and `**Vendor:**` (the backend
identity). A tool that ships several independent backends lists them
joined by `+`, and each counts as a vendor. The scorer reads them and
applies one rule per contract **class**:

- **vendor-backed** → GREEN once **two or more distinct backend vendors**
  implement it. One backend, however good, is a *default*, not
  neutrality. Interface specs do not count — only shipping backends do.
- **agnostic** → GREEN by construction: a single vendor-neutral spec
  serves every backend, so there is no vendor to be neutral *between*.
- **single-organisation** → GREEN by exemption: the capability is bound
  to one organisation's data model (e.g. ASF governance rosters); there
  is no vendor choice to make.

The overall score is `green contracts / total contracts` — a hard,
falsifiable number. It moves only on shipping backends: add a second
vendor for a contract and it flips to green on the next run; remove a
backend and its contract flips back. The same rule then classifies every
**skill**: *capability-pure*
if it names no backend, *portable* if every backend it invokes has an
alternative, and *vendor-coupled* only if it reaches for the sole
implementation of a capability.

The same tool also measures the **LLM-integration axis** on two fronts.
The *agent harness* (which runtime drives the skills): each substrate
tool — Magpie's own machinery — declares `**Harness:**`, the harness it
integrates with or `agnostic`, and a tool is harness-neutral when it is
agnostic or supports two or more harnesses. The *model endpoint* (which
LLM may receive data): the default-approved classes come straight from
the [`privacy-llm` registry](../tools/privacy-llm/models.md), which keys
approval on endpoint identity rather than vendor. Both appear in the
generated block below.

<!-- BEGIN vendor-neutrality-score — generated by `uv run --project tools/vendor-neutrality-score vendor-neutrality-score --markdown`; do not edit by hand -->

**Overall vendor-neutrality score: 21/22 capability contracts (95%).** Generated by [`tools/vendor-neutrality-score`](../tools/vendor-neutrality-score/); re-run it to refresh this section.

| Capability contract | Neutral? | Class | Backends today | Basis |
|---|---|---|---|---|
| `contract:agent-identity` | ✅ | agnostic | — | vendor-neutral by construction — one spec serves every backend |
| `contract:tracker` | ✅ | vendor-backed | Atlassian, Fossil, GitHub, SourceHut | 4 backend vendors: Atlassian, Fossil, GitHub, SourceHut; partial foundation, not counted: bitbucket, forgejo, gitlab |
| `contract:source-control` | ✅ | vendor-backed | Fossil, Git, GitHub, Jujutsu, Mercurial, SourceHut, Subversion | 7 backend vendors: Fossil, Git, GitHub, Jujutsu, Mercurial, SourceHut, Subversion; partial foundation, not counted: forgejo, gitlab |
| `contract:change-request` | ✅ | vendor-backed | Atlassian, GitHub, email | 3 backend vendors: Atlassian, GitHub, email; partial foundation, not counted: bitbucket, forgejo, gitlab |
| `contract:mail-archive` | ✅ | vendor-backed | ASF, GitHub, Google, SourceHut | 4 backend vendors: ASF, GitHub, Google, SourceHut; partial foundation, not counted: discourse |
| `contract:chat` | ✅ | vendor-backed | Discord, Slack | 2 backend vendors: Discord, Slack |
| `contract:mail-source` | ✅ | vendor-backed | ASF, Google, Maildir | 3 backend vendors: ASF, Google, Maildir |
| `contract:mail-create` | ✅ | vendor-backed | Google, Maildir | 2 backend vendors: Google, Maildir |
| `contract:cve-authority` | ✅ | vendor-backed | CVE.org, Vulnogram | 2 backend vendors: CVE.org, Vulnogram |
| `contract:report-relay` | ✅ | agnostic | — | vendor-neutral by construction — one spec serves every backend |
| `contract:scan-format` | ✅ | agnostic | — | vendor-neutral by construction — one spec serves every backend |
| `contract:report-store` | ✅ | agnostic | — | vendor-neutral by construction — one spec serves every backend |
| `contract:project-metadata` | ✅ | single-org | ASF | single-organisation capability (ASF); no vendor choice to make |
| `contract:release-staging` | ✅ | single-org | Nexus Repository Manager (ASF-hosted) | single-organisation capability (Nexus Repository Manager (ASF-hosted)); no vendor choice to make |
| `contract:security-cross-ref` | ✅ | vendor-backed | GitHub, OSV.dev | 2 backend vendors: GitHub, OSV.dev |
| `contract:typed-decision` | ✅ | vendor-backed | TypeSafe, self-hosted OpenAI-compatible | 2 backend vendors: TypeSafe, self-hosted OpenAI-compatible |
| `contract:people` | ✅ | vendor-backed | Atlassian, GitHub | 2 backend vendors: Atlassian, GitHub |
| `contract:security-model` | ✅ | vendor-backed | Alpha-Omega, agnostic | 2 backend vendors: Alpha-Omega, agnostic |
| `contract:security-tracker` | ✅ | vendor-backed | Atlassian, agnostic | 2 backend vendors: Atlassian, agnostic; partial foundation, not counted: asf-security-dash |
| `contract:body-field` | ✅ | agnostic | Atlassian, GitHub, agnostic | vendor-neutral by construction — one spec serves every backend |
| `contract:hook-manager` | ✅ | vendor-backed | captainhook, cargo-husky, git-build-hook, git-code-format-maven-plugin, husky, lefthook, overcommit, pre-commit, prek, simple-git-hooks | 10 backend vendors: captainhook, cargo-husky, git-build-hook, git-code-format-maven-plugin, husky, lefthook, overcommit, pre-commit, prek, simple-git-hooks |
| `contract:sbom-pipeline` | ❌ | vendor-backed | Python | only 1 backend vendor (Python); needs 1 more |

**Per-skill assessment: 93/93 skills carry no vendor lock-in.** A skill is *capability-pure* when it names no backend at all, *portable* when every backend it names has an alternative (its contract is green), and *vendor-coupled* only when it reaches for a backend that is the sole implementation of a capability.

| Skill neutrality | Count |
|---|---|
| capability-pure (names no backend) | 20 |
| portable (named backends are swappable) | 73 |
| vendor-coupled (sole-backend dependency) | 0 |

Organization scope (declared, orthogonal to vendor): ASF = 16, agnostic = 77.

**LLM / agent-integration neutrality**

**Agent harness: 40/40 substrate tools run under any harness unchanged (100%).** Substrate tools are Magpie's own machinery; each declares the agent harness it integrates with (`**Harness:**`), or `agnostic`. A tool is neutral when it is harness-agnostic or supports two or more harnesses; *coupled* when it targets a single harness.

| Substrate tool | Substrate | Harness support | Verdict |
|---|---|---|---|
| `adversarial-review` | review | any | ✅ agnostic |
| `agent-guard` | action-guard | Antigravity, Claude Code, Codex, Copilot, Freehand, Goose, Grok, Junie, Kiro, OpenCode, Pi | ✅ portable |
| `agent-isolation` | sandbox | any | ✅ agnostic |
| `board-sync` | analytics | any | ✅ agnostic |
| `comdev-mcp-check` | setup | any | ✅ agnostic |
| `container-gateway` | sandbox | any | ✅ agnostic |
| `contributor-metrics` | analytics | any | ✅ agnostic |
| `dashboard-generator` | analytics | any | ✅ agnostic |
| `dev` | framework-dev | any | ✅ agnostic |
| `egress-gateway` | sandbox | any | ✅ agnostic |
| `maven-artifact-verify` | release | any | ✅ agnostic |
| `permission-audit` | sandbox | any | ✅ agnostic |
| `pilot-report-validator` | framework-dev | any | ✅ agnostic |
| `pr-management` | analytics | any | ✅ agnostic |
| `preflight-audit` | analytics | any | ✅ agnostic |
| `privacy-llm` | privacy | any | ✅ agnostic |
| `probe-templates` | sandbox | any | ✅ agnostic |
| `release-config` | release | any | ✅ agnostic |
| `release-management` | release | any | ✅ agnostic |
| `release-verify` | release | any | ✅ agnostic |
| `repo-hardening` | analytics | any | ✅ agnostic |
| `repo-health-config` | setup | any | ✅ agnostic |
| `reproducible-archive` | release | any | ✅ agnostic |
| `sandbox-lint` | sandbox | Antigravity, Claude Code, Codex, Cursor, Grok, Kiro, OpenCode | ✅ portable |
| `secret-prompt` | release | any | ✅ agnostic |
| `security-management` | analytics | any | ✅ agnostic |
| `security-tracker-stats-dashboard` | analytics | any | ✅ agnostic |
| `setup-preflight` | setup | any | ✅ agnostic |
| `skill-and-tool-validator` | framework-dev | any | ✅ agnostic |
| `skill-evals` | framework-dev | any | ✅ agnostic |
| `skill-lock` | action-guard | any | ✅ agnostic |
| `skill-reconciler-diff` | framework-dev | any | ✅ agnostic |
| `skill-token-count` | framework-dev, analytics | any | ✅ agnostic |
| `spec-inventory` | framework-dev, analytics | any | ✅ agnostic |
| `spec-loop` | framework-dev | Antigravity, Claude Code, Codex, Cursor, Freehand, Goose, Grok, Kiro, OpenCode, Pi | ✅ portable |
| `spec-status-index` | framework-dev, analytics | any | ✅ agnostic |
| `spec-validator` | framework-dev | any | ✅ agnostic |
| `symlink-lint` | framework-dev | any | ✅ agnostic |
| `vendor-neutrality-score` | framework-dev, analytics | any | ✅ agnostic |
| `vetted-ops` | sandbox | any | ✅ agnostic |

Harness → substrate tools it supports:

- **Antigravity** (3): `agent-guard`, `sandbox-lint`, `spec-loop`
- **Claude Code** (3): `agent-guard`, `sandbox-lint`, `spec-loop`
- **Codex** (3): `agent-guard`, `sandbox-lint`, `spec-loop`
- **Copilot** (1): `agent-guard`
- **Cursor** (2): `sandbox-lint`, `spec-loop`
- **Freehand** (2): `agent-guard`, `spec-loop`
- **Goose** (2): `agent-guard`, `spec-loop`
- **Grok** (3): `agent-guard`, `sandbox-lint`, `spec-loop`
- **Junie** (1): `agent-guard`
- **Kiro** (3): `agent-guard`, `sandbox-lint`, `spec-loop`
- **OpenCode** (3): `agent-guard`, `sandbox-lint`, `spec-loop`
- **Pi** (2): `agent-guard`, `spec-loop`
- **any harness** (37): `adversarial-review`, `agent-isolation`, `board-sync`, `comdev-mcp-check`, `container-gateway`, `contributor-metrics`, `dashboard-generator`, `dev`, `egress-gateway`, `maven-artifact-verify`, `permission-audit`, `pilot-report-validator`, `pr-management`, `preflight-audit`, `privacy-llm`, `probe-templates`, `release-config`, `release-management`, `release-verify`, `repo-hardening`, `repo-health-config`, `reproducible-archive`, `secret-prompt`, `security-management`, `security-tracker-stats-dashboard`, `setup-preflight`, `skill-and-tool-validator`, `skill-evals`, `skill-lock`, `skill-reconciler-diff`, `skill-token-count`, `spec-inventory`, `spec-status-index`, `spec-validator`, `symlink-lint`, `vendor-neutrality-score`, `vetted-ops`

**Model endpoint: neutral by construction — 4 default-approved endpoint classes across independent trust domains, plus adopter opt-in.** From the [`privacy-llm` registry](../tools/privacy-llm/models.md): the framework keys approval on *endpoint identity*, not on who hosts the model, so no single LLM vendor is privileged.

| Default-approved endpoint class | Examples |
|---|---|
| Claude Code itself | The agent invoking the skill |
| *.apache.org-hosted endpoints | An ASF-hosted inference endpoint at e.g. `inference.apache.org`; an in-tracker endpoint at `<project>.apache.org/llm/`. **Not** `llm.apache.org` — see carve-outs |
| Local-only inference | Ollama serving a local model, vLLM on the user's workstation, llama.cpp embedded in a CLI helper |
| Air-gapped on-prem | A PMC-hosted inference appliance on a private VLAN |

Every other endpoint is **opt-in** — the adopting project's security team declares it in `<project-config>/privacy-llm.md` (endpoint URL, data-residency contract, approver), so the choice is local and audited.

<!-- END vendor-neutrality-score -->

### What the number means

100% reads as: **every one of the ten capabilities already works across
more than one vendor** — no axis of the architecture privileges a single
vendor, and none is a design that assumes one. The last red cell, outbound
mail composition (`mail-create`), closed when the local **Maildir** backend
([`tools/maildir/`](../tools/maildir/)) landed as the second, non-Google
implementation: an offline, credential-free writer that files editable
drafts into a local Maildir for any mail client to send. A project that
cannot or will not depend on Gmail can now drive every draft-producing
skill. The number is not a finish line — new vendors keep arriving, and each
must clear the same two-backend bar — but it does mean there is no
vendor-locked capability left in the framework today.

The `change-request` gate — the pull-request review/merge contract that
every skill driving `gh pr` resolves through — went green in
[#669](https://github.com/apache/magpie/issues/669). `contract:tracker`
is green because Jira also handles issues, but Jira has no pull-request
model; so `change-request` is a *separate* contract, and it now ships
three backends across three vendors: GitHub pull requests
([`tools/github/`](../tools/github/)), patches on JIRA issues landed via
SVN ([`tools/jira-patch/`](../tools/jira-patch/)), and `[PATCH]` threads
on `dev@` landed via SVN ([`tools/mail-patch/`](../tools/mail-patch/)).
The two SVN-first backends delegate their terminal `land` to
`contract:source-control` and own only the proposal lifecycle. Every
skill that drives `gh pr` is now *portable* without a line of skill code
changing — the seam is the contract
([`tools/change-request/`](../tools/change-request/)), not the workflow.

## What "vendor neutral" does and does not claim

To keep the marketing honest and the engineering claim precise:

- **It does claim:** the architecture privileges no vendor; a range of
  backends work end-to-end on every axis today; nothing in the design
  blocks adding more; adding one is a contribution against a contract,
  not a fork.
- **It does not claim:** that every conceivable backend is already
  implemented and hardened. That is impossible for anyone and is not
  what neutrality means.

Where a single axis has exactly one reference backend working today
(e.g. VCS = Git), the precise status is documented above rather than
papered over — the neutrality is in the architecture and the open
extension point, and the roadmap to more backends is public and
labelled.

## See also

- [`PRINCIPLES.md` §10 — Vendor neutrality is non-negotiable](../PRINCIPLES.md#10-vendor-neutrality-is-non-negotiable)
- [`PRINCIPLES.md` §4 — Project autonomy is the structural starting point](../PRINCIPLES.md#4-project-autonomy-is-the-structural-starting-point)
- [`MISSION.md` § Affordability and vendor neutrality](../MISSION.md#affordability-and-vendor-neutrality--the-public-good-commitment)
- [`docs/labels-and-capabilities.md`](labels-and-capabilities.md) — the skill / tool / capability taxonomy this page reads as the neutrality mechanism
- [`docs/setup/privacy-llm.md`](setup/privacy-llm.md) — the six LLM-stack variants
- [`docs/rfcs/RFC-AI-0004.md` § Principle 3](rfcs/RFC-AI-0004.md#principle-3--vendor-neutrality) — vendor neutrality as a baseline ethics principle
- [`tools/vcs/`](../tools/vcs/) and [`tools/github/source-control.md`](../tools/github/source-control.md) — the VCS abstraction worked example
- [`docs/when-to-use-mods.md`](when-to-use-mods.md) — rules and decision rubric for additive Claude Code mods in family plugins
- [`docs/mode-economics.md`](mode-economics.md) — what each mode costs to run, per model class
