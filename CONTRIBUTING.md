<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Contributing](#contributing)
  - [English as code](#english-as-code)
  - [What this framework is](#what-this-framework-is)
  - [Repository layout](#repository-layout)
    - [Directory tree](#directory-tree)
  - [Skill families](#skill-families)
    - [Skill anatomy](#skill-anatomy)
  - [Tool families](#tool-families)
  - [Cross-cutting concerns](#cross-cutting-concerns)
  - [Agent harnesses](#agent-harnesses)
  - [Code in this repo](#code-in-this-repo)
    - [Python (uv-managed)](#python-uv-managed)
    - [Per-runtime probe templates](#per-runtime-probe-templates)
    - [Shell scripts](#shell-scripts)
  - [Getting set up](#getting-set-up)
    - [Agent settings](#agent-settings)
    - [Lightening the agent context](#lightening-the-agent-context)
  - [Making changes](#making-changes)
  - [Authoring with an agent](#authoring-with-an-agent)
  - [Running the dev loop](#running-the-dev-loop)
  - [Bumping the dev version](#bumping-the-dev-version)
    - [How the PR gets its checks](#how-the-pr-gets-its-checks)
  - [Opening a pull request](#opening-a-pull-request)
    - [Release branches and backports](#release-branches-and-backports)
    - [Stacking dependent pull requests](#stacking-dependent-pull-requests)
  - [Your first contribution](#your-first-contribution)
  - [Confidentiality](#confidentiality)
  - [Authoritative references](#authoritative-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Contributing

Thanks for helping improve this repository. It is the **generic,
project-agnostic framework** for agent-assisted repository
maintainership across ASF projects (and equally for any non-ASF
open-source community that wants in). The framework is named
**Apache Magpie** — see [`MISSION.md`](MISSION.md) for the
project's motivation, scope, and design commitments.

Before sending a patch, please skim this file end-to-end: it lays
out the layering the repository depends on, the cross-cutting
concerns every change must respect, and the dev loop CI enforces.
A patch that ignores any of these is hard to land no matter how
correct it is in isolation.

## English as code

The most important thing to understand about this repository,
before you make any change, is that **English is the primary
programming language here**. Not as metaphor — as engineering.

Sixty-some years ago, COBOL was designed around an ambitious idea:
let programmers write business logic in something close to plain
English (`MULTIPLY HOURS-WORKED BY HOURLY-RATE GIVING GROSS-PAY`),
on the theory that the compiler should meet humans halfway. The
idea was sound; the implementation wasn't. Compilers of the 1960s
could parse the syntax but not the meaning, so COBOL ended up
verbose, brittle, and still requiring programmer discipline to
write code the compiler could actually run. The full-English
vision was abandoned, and for the next half-century, programming
languages drifted in the *opposite* direction — more terse, more
rigorous, more demanding of the human, on the assumption that the
human would always be the one meeting the machine halfway.

**We have come full circle.** Today's interpreters can read
English. A modern coding agent — Claude Code, Codex, Antigravity,
any of the runtimes listed in
[Agent harnesses](#agent-harnesses) — reads a plain-English
description of a workflow (*"sweep the inbox since last week,
classify each message against the six triage classes, draft a
confirmation reply for each one that needs one"*) and executes
it. The compiler is now sophisticated enough that the
English-as-code vision actually works. COBOL was right about
where things should go; it was sixty years early on the question
of what would interpret it.

This repository is built on that observation. The skill files
under `skills/<name>/SKILL.md` are **programs**. They are
written in English. They are executed by an agent. They have
inputs, outputs, control flow, error handling, edge cases, and
unit tests (the eval suite under [`tools/skill-evals/`](tools/skill-evals/)).
A `SKILL.md` is no less code than a `.py` file — it is code at a
**higher abstraction level**, interpreted by a more capable
interpreter.

Traditional programming languages (Python and shell in this
repo) still have their place. They handle the deterministic
pieces where bit-exact output matters more than judgement — CVE
JSON emission, OAuth dance, archive parsing, dashboard rendering.
Those live under [`tools/`](tools/) as ordinary code with
ordinary tests. But they are the *minority* of the surface area.
The bulk of what this project does — assess a security report,
classify a PR, mentor a contributor, allocate a CVE — is encoded
in English-language skill files. That is the project's bet, and
it is the bet you need to internalise before contributing.

Four practical consequences:

- **A change to a skill file is a code change.** Treat it like
  one. Run the eval suite. Think about boundary conditions. Add
  the equivalent of a regression test (an eval fixture) for the
  bug you fixed. The fact that the file ends in `.md` does not
  make it a doc — it makes it a program with a markdown syntax.
- **A change to a tool's `tool.md` is a code change.** Tool
  contracts in markdown are read by the skills at runtime;
  rewording the contract is rewording the API.
- **English code uses semantic line breaks ([SemBr](https://sembr.org)).**
  Most programming language styles format one statement per line.
  Because Magpie skills and documents are programs written in English, they follow the same convention: lines break at natural linguistic boundaries (one sentence per line, or at clause boundaries where appropriate).
  This makes single-sentence edits produce single-line git diffs without rewrapping entire paragraphs.
- **You author both layers agentically** — see
  [Authoring with an agent](#authoring-with-an-agent) below. The
  loop is the same whether the artefact is an English skill file
  or a Python bridge, because the meta-level operation (state
  intent, iterate, probe edges, test) is the same. Only the
  feedback signal differs — eval suite for the English layer,
  `pytest` / `ty` / `ruff` for the traditional-language layer.

Read the rest of this guide with that frame in mind. When
something looks like "just documentation", check whether it
sits under `skills/` or `tools/<system>/tool.md`. If it
does, it's code — and the rules for changing code apply.

## What this framework is

Four streams of day-to-day work, all built on the same skill +
tool + sandbox + HITL substrate:

- **Security-issue handling** — inbound triage, deduplication,
  agent-drafted reporter replies under human review, CVE
  allocation, audit-logged tracking through publication.
- **Issue and PR triage and management** — including audit-tool
  findings ingested as actionable issues.
- **Conversational contributor mentoring** — meeting new
  contributors where they are; the agent absorbs the mechanical
  review so the human conversation stays on design.
- **Development-cycle skills for committers and contributors** —
  multi-agent dev workflows, self-review and pre-flight patterns,
  scoped agent-drafted patches under the developer's seat.

The framework is **project-agnostic by design**. Adopters configure
their identity, rosters, canned responses, release trains, and
security model in their own `<project-config>/` directory in their
adopter tracker repo, alongside a gitignored snapshot of this
framework managed by the
[`setup`](plugins/magpie-setup/skills/setup/SKILL.md) skill.
None of that adopter-side content lives here.

The framework's normative commitments are codified in
[RFC-AI-0004](docs/rfcs/RFC-AI-0004.md) — six principles
(HITL, sandbox, vendor neutrality, conversational + correctable,
write-access discipline, privacy by design) that every change
must respect. If you only read one document before contributing,
read that one.

## Repository layout

The tree has four layers, each with a clearly-scoped job. A
skill running against an adopter project must be able to resolve
every piece of context it needs from some combination of the four
— no hard-coded project assumptions anywhere in this repo.

- **Root docs** carry the cross-cutting rules every contributor
  and agent is expected to have read.
  [`README.md`](README.md) is the framework overview and adoption
  entry point. [`AGENTS.md`](AGENTS.md) is the editorial contract:
  tone, brevity, confidentiality, linking conventions, the
  placeholder substitution rule (`<PROJECT>`, `<tracker>`,
  `<upstream>`, `<security-list>`). [`MISSION.md`](MISSION.md) is
  the establishment proposal that explains why the project exists.
  [`docs/rfcs/`](docs/rfcs/) holds the normative RFCs.
- **Skills** live in their family plugin, [`plugins/magpie-<family>/skills/<alias>/`](plugins/);
  the flat [`skills/`](skills/) tree links to each by its full name.
  Each is a `SKILL.md` that encodes one workflow. Skills use the
  `<PROJECT>` / `<tracker>` / `<upstream>` placeholders everywhere
  and resolve them at runtime; they must not contain project-
  specific strings.
- **Tools** live under [`tools/`](tools/), one subtree per
  external system the skills talk to. Each subtree is
  project-agnostic. Adapter-side variables are declared in the
  subtree and filled in by the adopter's `<project-config>/`.
- **Project template** under [`projects/_template/`](plugins/magpie-setup/templates/)
  is the bootstrap scaffold for an adopter's `<project-config>/`
  directory. The adopter clones it into their own tracker repo
  and fills in the TODOs.

### Directory tree

```text
.
├── README.md             # Framework overview + adoption entry point
├── MISSION.md            # Project-establishment proposal (the why)
├── AGENTS.md             # Editorial contract: tone, placeholders, linking
├── CONTRIBUTING.md       # This file
├── docs/
│   ├── rfcs/             # Normative RFCs — RFC-AI-0002 onward
│   ├── setup/            # Adoption, sandbox, privacy-LLM docs
│   ├── security/         # Human-facing security-team docs
│   ├── issue-management/ # Issue-* skill docs
│   ├── pr-management/    # PR-* skill docs
│   ├── mentoring/        # Mentor-skill docs
│   ├── modes.md          # The A/B/C/D mode model
│   └── mode-economics.md # Token-cost calibration for each mode
│
├── plugins/
│   ├── magpie-<family>/skills/<alias>/  # The skills, one plugin per family
│   └── magpie-setup/templates/          # Scaffold for an adopter's <project-config>/
├── skills/               # Flat tree of symlinks: skills/<name> → its family plugin
├── .claude/, .agents/, .github/, …      # Self-adoption links, so the skills run in this repo
│
├── projects/
│   └── _template         # Link to plugins/magpie-setup/templates/
│
├── tools/                # Project-agnostic adapters per external system
│   ├── github/           # Forge + tracker bridge (read + write)
│   ├── jira/             # Tracker bridge (read + write, Python stdlib)
│   ├── gmail/            # Mail backend (read + write + drafts)
│   ├── ponymail/         # Archive viewer (read-only)
│   ├── mail-source/      # Abstract mail-backend contract; imap/ + mbox/ stubs
│   ├── cve-tool-vulnogram/  # ASF CVE allocation and records (Python)
│   ├── cve-org/          # MITRE CVE Services v2 (publication check)
│   ├── privacy-llm/      # Redactor + checker (per RFC-AI-0004 §6)
│   ├── agent-isolation/  # Bubblewrap sandbox + network allowlist
│   ├── sandbox-lint/     # Lint settings.json for sandbox correctness
│   ├── skill-and-tool-validator/  # Validate SKILL.md frontmatter + links + placeholders
│   ├── skill-evals/      # Behavioral eval harness for skill steps
│   ├── dashboard-generator/  # HTML dashboard reference impl (Python stdlib)
│   ├── pr-management/    # Deterministic core of the pr-management skills (triage, stats dashboard)
│   ├── security-tracker-stats-dashboard/  # Security-side stats
│   ├── probe-templates/  # Boilerplate for sandbox-probe scripts
│   └── dev/              # Local checkers (placeholders, agent pre-commit)
│
├── .pre-commit-config.yaml   # prek hook set (see "Running the dev loop")
├── pyproject.toml            # Workspace-level Python config
├── uv.lock                   # Reproducible Python lockfile
└── .github/                  # CI: pre-commit (incl. lychee), zizmor, ISSUE_TEMPLATE
```

The adopter-side `.apache-magpie/` snapshot, the per-user
`user.md`, and the `<project-config>/` directory all live in the
**adopter's** tracker repo, not here. The framework never carries
those files.

## Skill families

A skill is a single workflow the agent runs end-to-end with the
maintainer in the loop. Each skill is a markdown file (`SKILL.md`)
with YAML frontmatter, often supported by sibling step-detail files
and bundled scripts. The skill router reads only the frontmatter
`description` field to decide whether to load the skill; the body
is loaded only after the decision.

| Family | Skills (flat names) | Purpose |
|---|---|---|
| Security reports (`security-*`) | `security-issue-*`, `security-cve-*`, `security-model-*` | Confidential report handling, CVE publication, and security-model maintenance. See [`docs/security/`](docs/security/README.md). |
| Pull requests (`pr-management-*`) | `pr-management-triage`, `pr-management-code-review`, `pr-management-thread-mentor`, `pr-management-merge-candidates`, `pr-management-shepherd`, `pr-management-stack-review`, `pr-management-stats`, `pr-stale-sweep`, `pre-first-pr-check`, `reviewer-routing` | Maintainer-side PR queue management, review, and contributor mentoring. See [`docs/pr-management/`](docs/pr-management/README.md). |
| Mentoring (`magpie-mentoring`) | `mentoring-welcome`, `newcomer-issue-explainer`, `good-first-issue-author`, `good-first-issue-sweep`, `newcomer-pr-discovery` | Welcome contributors, explain issues, prepare newcomer tasks, and discover study-worthy PRs. See [`docs/mentoring/`](docs/mentoring/README.md). |
| Issues (`issue-*`) | `issue-*` | Issue triage, reproduction, fix drafting, reassessment, and backlog reporting. See [`docs/issue-management/`](docs/issue-management/README.md). |
| Project rules and setup (`setup-*`) | `setup`, `setup-isolated-setup-install`, `setup-isolated-setup-verify`, `setup-isolated-setup-update`, `setup-isolated-setup-doctor`, `setup-override-upstream`, `setup-privacy-llm`, `setup-shared-config-sync`, `setup-status`, `setup-upgrade`, `setup-upstream-fix`, `setup-welcome-guide` | Framework adoption, agent isolation, project rules, and shared-config sync. See [`docs/setup/`](docs/setup/README.md). |
| Repository health (`repo-health-*`) | Audits and `audit-finding-fix` | Audits and fixes for dependency, workflow, license, runner, and test-maintenance findings. See [`docs/repo-health/`](docs/repo-health/README.md). |
| Local code review (`pairing-*`) | `pairing-self-review`, `pairing-multi-agent-review` | Developer-side self-review and multi-agent review before opening a pull request. See [`docs/pairing/`](docs/pairing/README.md). |
| Committer readiness and onboarding (`contributor-growth-*`) | `contributor-*`, `committer-onboarding`, `onboarding-concierge` | Readiness signals, nomination support, and onboarding. ASF-specific. See [`docs/contributor-growth/`](docs/contributor-growth/README.md). |
| Skill tools (`utilities-*`) | `write-skill`, `optimize-skill`, `optimize-agents-md`, `pre-release-sweep`, `prepare-for-agents`, `skill-reconciler`, `report-framework-issue`, `list-skills` | Discover, author, and maintain skills, prepare a repository for agentic contributions, and report framework bugs. See [`docs/utilities/`](docs/utilities/README.md). |
| Releases (`release-*`) | `release-*` | ASF release lifecycle and records. ASF-specific. See [`docs/release-management/`](docs/release-management/README.md). |

Each skill's frontmatter `description` is the agent-router contract.
Be precise — vague descriptions cause the router to load the wrong
skill or miss the right one. The
[`skill-and-tool-validator`](tools/skill-and-tool-validator/README.md) catches the
common shapes of bad description (action-inventory, distinct-from-
sibling-skill, chain-handoff narrative).

### Skill anatomy

A skill directory typically contains:

- **`SKILL.md`** — the main workflow document. YAML frontmatter
  (name, description, license) followed by the procedure.
- **Step-detail files** — one per substantial step (`step-1-…md`,
  `step-2-…md`, …) for multi-step skills.
- **Bundled scripts** — `tools/<skill>-helpers/` or inline scripts
  the skill invokes deterministically (these don't need an LLM).
- **Fixtures + evals** — under [`tools/skill-evals/evals/<skill>/`](tools/skill-evals/evals/),
  one fixture directory per step + case combination, each with
  an `expected.json` the model output must match.

Skills must follow the **proposal → confirm → apply** pattern for
any mutation: surface the action and the diff, wait for explicit
maintainer confirmation, then execute. Read-only inspection is fine
without confirmation; anything that writes to a tracker, posts a
comment, sends an email, or modifies the filesystem is gated.

## Tool families

Tools are project-agnostic adapters to external systems. Each
subtree has a `tool.md` or `README.md` documenting the adapter
surface and what variables the active project's `<project-config>/`
needs to fill in.

| Family | Tools | What they bridge to |
|---|---|---|
| Forge / tracker | `github/`, `gitlab/`, `forgejo/`, `bitbucket/`, `sourcehut/`, `fossil/`, `jira/` | GitHub Issues + PRs (full); GitLab (partial, read-only); Forgejo / Gitea (partial); Bitbucket Cloud + Data Center pull requests (partial); SourceHut; Fossil; JIRA (read + write Python bridge) |
| Mail | `gmail/`, `ponymail/`, `mail-source/imap/`, `mail-source/mbox/` | Gmail (full); PonyMail archive (read-only); IMAP + mbox stubs |
| CVE workflow | `vulnogram/`, `cve-org/` | ASF Vulnogram (CVE allocation + JSON generation); MITRE CVE Services v2 |
| Runtime / safety | `agent-isolation/`, `privacy-llm/`, `sandbox-lint/` | Bubblewrap + network-allowlist sandbox; redactor + checker for privacy-LLM gating; settings.json linter |
| Dev loop | `skill-and-tool-validator/`, `skill-evals/`, `dev/` | SKILL.md validation; behavioral eval harness; local placeholder + pre-commit checkers |
| Reporting | `dashboard-generator/`, `pr-management/`, `security-tracker-stats-dashboard/` | HTML dashboards for maintainer + security review |
| Authoring | `probe-templates/` | Boilerplate scaffold for sandbox probes |

New tool subtrees follow the same pattern: a `tool.md` or
`README.md`, an adapter-surface declaration with variables the
adopter fills in, and (for code) a `pyproject.toml`.

## Cross-cutting concerns

Every change must respect these six principles
([RFC-AI-0004](docs/rfcs/RFC-AI-0004.md)). They cut across all
skills and all tools.

1. **Human-in-the-loop on every state change.** Every write,
   transition, comment, mail send, label flip, or filesystem
   mutation needs explicit maintainer confirmation. Read-only
   inspection is fine without confirmation; a skill that auto-
   applies without confirmation is a bug.
2. **Secure sandbox by default.** Agent processes run inside a
   `bubblewrap` sandbox with a network allowlist (see
   [`tools/agent-isolation/`](tools/agent-isolation/) and the
   [`setup-isolated-setup-*`](skills/) skill family).
   Skills must not assume unrestricted host access; tools that
   need network access declare the hosts they reach.
3. **Vendor neutrality.** Skills are markdown-with-YAML, not
   vendor-specific prompts. Anywhere a project-specific name
   would go, use the placeholders `<PROJECT>` / `<tracker>` /
   `<upstream>` / `<security-list>` / `<private-list>` /
   `<default-branch>` — the `check-placeholders` prek hook
   catches violations. Per-CLI harness ports are tracked at
   issues [#313](https://github.com/apache/magpie/issues/313)–[#322](https://github.com/apache/magpie/issues/322).
4. **Conversational, correctable.** A maintainer override
   (`.apache-magpie-overrides/<skill>.md` in the adopter repo)
   modifies skill behaviour without forking the framework. The
   [`setup-override-upstream`](plugins/magpie-setup/skills/override-upstream/SKILL.md)
   skill promotes useful overrides back into the framework as PRs.
5. **Write-access discipline.** Outbound messages (PR comments,
   reporter emails, mailing-list posts) are *always* drafted for
   review, never sent autonomously. See AGENTS.md for the draft
   format and threading rules.
6. **Privacy by design.** Private data goes only to LLMs the
   adopter's PMC has approved. The
   [`tools/privacy-llm/`](tools/privacy-llm/) subtree carries the
   redactor and the per-mailing-list gating contract; reporter PII
   on `<security-list>` is redacted with a local map, `<private-list>`
   content never reaches a non-approved LLM. Full design in
   [`docs/setup/privacy-llm.md`](docs/setup/privacy-llm.md).

The placeholder discipline (3) is enforced mechanically:
[`tools/dev/check-placeholders.sh`](tools/dev/check-placeholders.sh)
fails the commit if it finds hardcoded project names like
`apache/airflow` or `Apache Airflow` inside `skills/` or
`tools/`. The others are enforced by reviewer taste + skill-
validator + eval cases.

## Agent harnesses

The framework has two **reference implementations** today —
[OpenCode](https://opencode.ai/), which is open source and
model-agnostic (so it can drive every LLM backend), and
[Claude Code](https://www.anthropic.com/claude-code), powered by
Anthropic subscriptions. Both load skills from `skills/<name>/SKILL.md`
(exposed to every harness through the committed `.agents/skills/`
symlink tree), read MCP servers from the runtime's own config, and
apply the sandbox from `setup-isolated-setup-install`. A third runtime,
[OpenAI Codex](https://github.com/openai/codex), reads the
`.agents/skills/` tree natively and ships an in-tree sandbox profile and
HITL exec-policy rules; its adapter is **experimental** — see the
[Codex harness guide](docs/adapters/harnesses/codex.md).

RFC-AI-0004 §3 commits the framework to **vendor neutrality across
LLM backends** — [`docs/prerequisites.md`](docs/quick-start/prerequisites.md) and
[`docs/vendor-neutrality.md`](docs/vendor-neutrality.md) carry the
authoritative agent harness matrix. The current state per harness:

| Harness | State | Tracking |
|---|---|---|
| OpenCode | Reference implementation, fully supported | — |
| Claude Code | Reference implementation, fully supported | — |
| Codex CLI | Experimental first-class adapter — reads `.agents/skills/` natively, ships in-tree sandbox + HITL rules | [#313](https://github.com/apache/magpie/issues/313) |
| Antigravity (CLI `agy`) | Experimental agent harness, the successor to Gemini CLI: native skills, user-scope action guard, runner, terminal sandbox and permission rules; sandbox parity gaps remain — see the [harness guide](docs/adapters/harnesses/antigravity.md) | [#314](https://github.com/apache/magpie/issues/314) |
| Local LLM (Ollama / llama.cpp / vLLM) | OpenAI-compatible endpoints with calibrated model floors (70B+ / 8B–14B) — see the [harness guide](docs/adapters/harnesses/local-llm.md) | [#315](https://github.com/apache/magpie/issues/315) |
| Cursor (Composer + Agent CLI) | Reads `.agents/skills/` natively; per-action confirmation and Composer/Agent CLI — see the [harness guide](docs/adapters/harnesses/cursor.md) | [#316](https://github.com/apache/magpie/issues/316) |
| Aider | Multi-model terminal pair programming CLI; per-action confirmation and on-demand skill ingestion — see the [harness guide](docs/adapters/harnesses/aider.md) | [#317](https://github.com/apache/magpie/issues/317) |
| GitHub Copilot CLI + Coding Agent | Standalone CLI and server-side Coding Agent; Draft PR boundary and clean-env isolation — see the [harness guide](docs/adapters/harnesses/copilot.md) | [#318](https://github.com/apache/magpie/issues/318) |
| Goose (CLI `goose`) | Experimental agent harness: one per-user plugin install adds the skills and a `PreToolUse` guard hook, and `agent-iso goose` runs the whole Goose process in sandbox-runtime, in approve mode — see the [harness guide](docs/adapters/harnesses/goose.md) | [#319](https://github.com/apache/magpie/issues/319) |
| Amazon Q Developer CLI | Not yet ported | [#320](https://github.com/apache/magpie/issues/320) |
| JetBrains Junie (CLI + IDE plugin) | Reads `.agents/skills/` and `AGENTS.md` natively; `PreToolUse` action guard (hooks are Early Access) — see the [harness guide](docs/adapters/harnesses/junie.md) | [#321](https://github.com/apache/magpie/issues/321) |
| OpenHands | Not yet ported | [#322](https://github.com/apache/magpie/issues/322) |
| Pi (CLI `pi`) | Experimental agent harness: native skills, and one per-user package install that adds an action guard, permission rules and an OS sandbox for bash, which Pi itself lacks — see the [harness guide](docs/adapters/harnesses/pi.md) | — |

The table lists **harnesses** — the agent that reads the skills — not the
editors they run in. A JetBrains IDE, for instance, hosts an agent rather than
being one: `JetBrains Junie` above is JetBrains' *own* agent, ported separately from
running Claude Code inside IntelliJ IDEA or PyCharm is the
fully-supported Claude Code row, with nothing extra to install. See
[the JetBrains section of `marketplace.md`](docs/setup/marketplace.md#jetbrains-ides-intellij-idea-pycharm-goland-).

MCP servers used by the reference runtimes today: Slack, Gmail,
Google Calendar, Google Drive, plus framework-internal ones for
the ponymail / incubator-mail / incubator-reports surfaces. GitHub Copilot,
Goose, Cursor, and Antigravity discover MCP servers natively through their
respective IDE/client configuration formats alongside their native skill discovery.

## Code in this repo

The framework's primary programming language is English — skill
files under `skills/` and tool contracts under `tools/`
are programs executed by the agent (see
[English as code](#english-as-code)). Several deterministic
operations are also implemented in traditional programming
languages where bit-exact output matters more than judgement.
This section covers the traditional-language code; the English
layer is covered under [Skill families](#skill-families) and
[Tool families](#tool-families) above.

### Python (uv-managed)

All Python lives under `tools/`, each as its own `uv`-managed
package with `pyproject.toml`. The workspace's `uv.lock` at the
repo root pins versions across all packages.

| Package | Purpose |
|---|---|
| [`tools/cve-tool-vulnogram/generate-cve-json/`](tools/cve-tool-vulnogram/generate-cve-json/) | Emits paste-ready CVE 5.x JSON from a tracker body. Invoked by `security-issue-sync` and `security-cve-allocate`. |
| [`tools/cve-tool-vulnogram/oauth-api/`](tools/cve-tool-vulnogram/oauth-api/) | OAuth helper for Vulnogram API authentication. |
| [`tools/gmail/oauth-draft/`](tools/gmail/oauth-draft/) | Gmail OAuth helper for the drafts-only mail-source flow. |
| [`tools/skill-and-tool-validator/`](tools/skill-and-tool-validator/) | Validates `SKILL.md` frontmatter, internal links, and placeholder discipline. |
| [`tools/skill-evals/`](tools/skill-evals/) | Behavioral eval harness for skill steps. Pure-stdlib runner; no third-party deps. |
| [`tools/sandbox-lint/`](tools/sandbox-lint/) | Lints `settings.json` for sandbox-correctness regressions. |
| [`tools/privacy-llm/checker/`](tools/privacy-llm/checker/) | Verifies that data destined for an LLM matches the privacy-LLM policy. |
| [`tools/privacy-llm/redactor/`](tools/privacy-llm/redactor/) | Redacts reporter PII before content reaches a non-approved LLM. |

The packages require Python 3.14, and the workspace runs on it (the root
`.python-version` pins it for `uv`, locally and in CI). Nothing runs on the
machine's own `python3`: every tool, hook and skill step starts Python through
the `magpie-python` launcher (`plugins/magpie-setup/launcher/magpie-python`), which
runs an installed 3.14 and never a project `.venv`, uv config or uv cache.
Inside this repository, prek and CI run that file in place; adopters install it
to `~/.local/bin` (`/magpie-setup:upgrade` gives the command). The
`check-no-bare-python` hook keeps it that way.

Common invocation pattern (run from the package directory):

```bash
cd tools/cve-tool-vulnogram/generate-cve-json
uv run pytest                  # unit tests
uv run ruff check              # lint
uv run ruff format             # auto-format (check-only in CI)
```

Type-check from the repository root: the runner adds the workspace's shared
ty rules (`tools/dev/shared/ty.toml`), which a bare `uv run ty check` in a
package would not, and checks every package in a few seconds:

```bash
tools/dev/run-workspace-check.sh ty "ty check"
```

To run a package's CLI from the repo root:

```bash
uv run --project tools/cve-tool-vulnogram/generate-cve-json generate-cve-json <N> --attach
```

`skill-evals` is a special case — pure stdlib, no `uv` needed:

```bash
PYTHONPATH=tools/skill-evals/src sh plugins/magpie-setup/launcher/magpie-python -m skill_evals.runner \
    tools/skill-evals/evals/security-issue-import/
```

### Per-runtime probe templates

[`tools/probe-templates/<runtime>/`](tools/probe-templates/) holds the
probe scripts the [`issue-reproducer`](plugins/magpie-issue/skills/reproducer/SKILL.md)
skill hands to adopters.
They are written in the language of the project being probed
(today `groovy/`), because they exist to exercise that language's
semantics; they are templates, not framework code, and the framework
never runs them.
Templates for other runtimes are welcome via PR.

### Shell scripts

- [`tools/agent-isolation/`](tools/agent-isolation/) holds the
  shell scripts (`agent-iso.sh`, sandbox status-line helpers,
  the placeholder pre-commit script) that wire the agent into
  the bubblewrap sandbox. POSIX bash.
- [`tools/dev/`](tools/dev/) holds the local pre-commit checkers
  invoked from `.pre-commit-config.yaml`.

Shell scripts are deterministic — no agent in the execution path
— so they are tested by running them and observing the output.

## Getting set up

You need these tools on your machine:

- **`uv`** — the Python runner for every Python package.
  `curl -LsSf https://astral.sh/uv/install.sh | sh` or your package
  manager.
- **Python 3.14** — `uv python install 3.14`. The `magpie-python` launcher the
  hooks run never downloads an interpreter, so install it once.
- **`prek`** — the `pre-commit`-compatible hook runner.
  `uv tool install prek` or `pipx install prek`.
- **`gh` CLI** — needed to drive tracker reads (and writes) if you
  run any skill end-to-end. `brew install gh` or equivalent.

First-time clone:

```bash
git clone git@github.com:apache/magpie.git
cd magpie
uv python install 3.14         # the hooks' launcher runs only an installed one
uv tool install prek
prek install                   # install the repository's pre-commit hook
prek run --all-files --skip workspace-pytest   # every hook but the tests, on every file
```

For an existing clone or linked worktree, verify the hook before reinstalling it:

```bash
test -x "$(git rev-parse --git-common-dir)/hooks/pre-commit" || prek install
```

This checks the repository-local hook shared by linked worktrees and used by Magpie's global dispatcher.
A different `core.hooksPath` can leave this hook installed but unused.
If you use one, also verify that commits run this repository's `prek` checks.
Do not set `core.hooksPath` to `.git/hooks`: in a linked worktree, `.git` is a file.

The hooks are described in detail under [Running the dev loop](#running-the-dev-loop).

**Do not install Magpie from a marketplace to work on it.** This repo
**self-adopts**: the committed `magpie-<skill>` symlinks point at the live
`skills/` source, so a fresh clone already runs the skills you are editing.
That is the default here — `/magpie-setup` detects the framework checkout and
takes `method:local`, and a remote method against it is refused (a snapshot of
the framework into itself would shadow the live source with a stale copy). Run
`/magpie-setup method:local` only if the symlinks are missing or stale. A
marketplace or snapshot install would layer a *second*, older copy of the same
skills over your working tree.

Because of that, **the skill names you type here are the single-token form** —
`/magpie-pr-management-code-review`, not `/magpie-pr-management:code-review`.
The colon form is the marketplace one, and it is what the user-facing docs
show; see
[Skill names differ by install method](docs/setup/marketplace.md#skill-names-differ-by-install-method).

If you intend to actually run framework skills against an adopter
project (not just edit the framework), follow the
[`setup-isolated-setup-install`](plugins/magpie-setup/skills/isolated-setup-install/SKILL.md)
skill to install the bubblewrap sandbox and pinned tools, then
[`setup-isolated-setup-verify`](plugins/magpie-setup/skills/isolated-setup-verify/SKILL.md)
to confirm the install. The install tutorial lives at
[`docs/setup/install-recipes.md`](docs/quick-start/other-install-methods.md).

### Agent settings

The committed [`.claude/settings.json`](.claude/settings.json) is the floor every
contributor shares: the sandbox, every `deny` and `ask` rule, the plugin wiring, the
vetted-ops read path, and the MCP tools of the families this repository uses.
Everything else (the `gh` read allows, the remaining sandbox exclusions, extra network
domains, and paths for your own tools such as GnuPG or Docker) ships as
[`tools/agent-isolation/claude-settings.local.template.json`](tools/agent-isolation/claude-settings.local.template.json)
and belongs in your gitignored `.claude/settings.local.json`, which Claude Code layers on
top. [`setup-isolated-setup-install`](plugins/magpie-setup/skills/isolated-setup-install/SKILL.md) puts it
in place, and `setup update` reconciles it whenever the template changes; both hand you
the copy, since an agent cannot write its own settings. The local file is per
worktree; `setup worktree-init` reconciles each new one. Keep your own additions in the
same file: reconciliation only adds what the template gained and asks before removing
what it dropped. CI lints the two layered together against the baseline (`sandbox-lint`).

If you set this repository up while `.claude/settings.json` was untracked (#1671), your
copy may hold personal entries: before pulling, diff it against the committed floor and
move anything personal into `.claude/settings.local.json`. That copy was gitignored, and
`git pull` silently overwrites an ignored file, so back it up first in your own terminal
(`cp .claude/settings.json .claude/settings.json.bak`; the agent sandbox cannot touch it).

Codex and Copilot CLI block every shell command in this repository until you stage their guard engine
once per machine, in your own terminal: see
[The framework checkout](docs/setup/staged-guard-engine.md#the-framework-checkout).

### Lightening the agent context

Many skills in this repository are runtime workflows for adopters
(security triage, PR management, CVE allocation). They have no use
while you are *editing the framework itself*, but they still load
into the agent's context window and crowd out the files you
actually need to read.

Opt out per skill by adding a `.claude/settings.local.json` to your
clone (gitignored) and listing the skills you want disabled:

```json
{
  "$schema": "https://json.schemastore.org/claude-code-settings.json",
  "skillOverrides": {
    "magpie-pr-management-code-review": "off",
    "magpie-pr-management-thread-mentor": "off",
    "magpie-pr-management-stats": "off",
    "magpie-pr-management-triage": "off",
    "magpie-security-cve-allocate": "off",
    "magpie-security-issue-deduplicate": "off",
    "magpie-security-issue-fix": "off",
    "magpie-security-issue-import": "off",
    "magpie-security-issue-import-from-md": "off",
    "magpie-security-issue-import-from-pr": "off",
    "magpie-security-issue-invalidate": "off",
    "magpie-security-issue-sync": "off",
    "magpie-setup-isolated-setup-install": "off",
    "magpie-setup-isolated-setup-update": "off",
    "magpie-setup-isolated-setup-verify": "off",
    "magpie-setup-override-upstream": "off",
    "magpie-setup-shared-config-sync": "off",
    "magpie-setup": "on",
    "magpie-write-skill": "on"
  }
}
```

The file is per-clone and per-user; nothing from it gets committed.
Flip a skill back to `"on"` (or remove the entry) when you start
working on that area.

## Making changes

Think about **which layer the change belongs in** before you start
editing:

| You want to change … | Edit under … |
|---|---|
| The framework's overall purpose, mission, or scope | [`MISSION.md`](MISSION.md) |
| A normative principle that cuts across the framework | [`docs/rfcs/`](docs/rfcs/) (new RFC) |
| An editorial / confidentiality / placeholder rule | [`AGENTS.md`](AGENTS.md) |
| A skill's workflow | [`skills/<name>/SKILL.md`](skills/) |
| An adapter surface for an external system | the matching [`tools/<system>/`](tools/) subtree |
| Bootstrap scaffolding for an adopter `<project-config>/` | [`projects/_template/`](plugins/magpie-setup/templates/) |
| Sandbox / privacy-LLM / dev-loop infrastructure | [`tools/agent-isolation/`](tools/agent-isolation/), [`tools/privacy-llm/`](tools/privacy-llm/), [`tools/dev/`](tools/dev/) |
| Anything project-specific (canned reply, milestone convention, scope label) | **not in this repo** — that lives in the adopter's `<project-config>/` |

Rules of thumb for each layer:

- **Root docs, skills, and tool adapters are project-agnostic.**
  Never paste concrete names into them. Use `<PROJECT>` /
  `<tracker>` / `<upstream>` / `<security-list>` placeholders.
  URL targets in markdown links may point at concrete paths so the
  links stay clickable during review — the placeholder lives in
  the visible label only. Enforced by the `check-placeholders`
  prek hook.
- **Skills never mutate state without user confirmation.** If you
  add a new action, write the proposal / confirm / apply shape into
  the skill and the guardrails into AGENTS.md. See the existing
  skills for the pattern. The skill-evals suite has explicit
  guardrail cases that catch unconfirmed mutations.
- **Tool adapters declare their adopter-side variables.** If a
  recipe varies per project (different Gmail domains, different
  GitHub org, different board node IDs), the adapter declares the
  variable and the active project's `<project-config>/project.md`
  fills it in. The adapter does *not* read `<project-config>/`
  itself — the calling skill resolves the variable and passes it
  via environment.
- **Skill behaviour changes require eval updates.** If you change
  what a skill should output for a given input, the corresponding
  eval case under [`tools/skill-evals/evals/<skill>/`](tools/skill-evals/evals/)
  needs its `expected.json` updated in the same PR. See AGENTS.md
  *Keeping evals and mode-economics in sync* for the rule.

## Authoring with an agent

Most contributions to this repository are authored **agentically**,
in a conversation between you and a coding agent (Claude Code today;
any of the harnesses tracked in [Agent harnesses](#agent-harnesses)
once their adapters land). The loop is different from traditional
programming, and worth describing explicitly — getting the rhythm
right is the difference between a smooth contribution and a
frustrating one.

What the project expects from an AI-assisted contribution — licensing, the `Generated-by:` trailer, disclosure, and human ownership of the change — is set out in [`docs/ai-contribution-policy.md`](docs/ai-contribution-policy.md), which follows the [ASF Generative Tooling Guidance](https://www.apache.org/legal/generative-tooling.html).

**The framework is code at two abstraction levels.** The bulk —
skills, tool contracts, RFCs — is English, executed by an agent
(see [English as code](#english-as-code)). The minority — Python
and shell bridges under [`tools/`](tools/) — is traditional-
programming-language code, executed by `python` / `bash`. Both
layers are best authored by describing intent to the agent and
reviewing the diff, not by typing each line by hand. The artefact
you ship is text; the *method* by which the text gets produced is
a conversation.

**Lead with intent, not with code.** When you sit down to make a
change, open with **what** you want and **why** — not a code
snippet, not a file path, not a half-drafted solution. The agent's
job is to figure out **how**. Examples of good opening prompts:

- *"I want `security-issue-triage` to also flag reports that arrive
  with a draft GHSA URL in the body. Why: those reports are
  almost always pre-coordinated by an external CNA, and the
  current flow treats them as fresh inbound — which wastes a
  triage cycle. Find the right step and propose the change."*
- *"Add a Bugzilla bridge per `tools/<system>/tool.md`. Why: see
  issue #302 — Apache OpenOffice is blocked on this. Don't write
  the full implementation yet; first show me the contract surface
  (subcommand list + flag shapes) and we'll iterate."*
- *"The placeholder linter is flagging a false positive on
  `<security-list>` inside a quoted block. Why: the rule is "no
  hardcoded project names in skill prose", and quoted examples
  *are* prose. Trace the rule, propose the narrowest fix that
  preserves the original intent, and run the existing tests."*

Each of these is **intent-first**. You're telling the agent the
shape of the answer and the constraint that matters, then handing
over the synthesis. The agent will surface decisions you didn't
think of (which is exactly what you want it to do) — and you'll
correct the ones it gets wrong.

**Iterate, don't dictate.** Once the agent proposes a change, treat
the proposal as a draft, not a final. The loop is:

1. **Agent proposes** — a diff, a new file, a refactor plan.
2. **You read carefully** — does the change match what you meant?
   Does it respect the placeholder convention? Does it follow the
   proposal / confirm / apply pattern? Does it touch files outside
   the intended layer?
3. **You push back specifically** — *"the variable name should
   match what `tools/jira/tool.md` calls it"*, *"this needs a
   guardrail case in the eval suite"*, *"don't add a comment that
   restates the function name"*. Specific corrections converge fast;
   vague ones produce mush.
4. **Agent revises** — and the loop repeats.
5. **Tests run** — `prek run --all-files --skip workspace-pytest`,
   then `prek run workspace-pytest --from-ref origin/main --to-ref HEAD`
   for the affected Python packages and the packages depending on them,
   and the eval suite for the affected skill.
   When something fails, the failure is part of the conversation —
   show the agent the error, let it diagnose.

The conversation usually converges in three or four rounds. If
it doesn't, the intent was probably under-specified — back up,
restate the goal more sharply, and try again from a clean turn.

**Probe boundary conditions explicitly.** This is the single
highest-leverage habit. After the agent has a working first cut,
ask:

- *"What happens if the field is empty? If it's malformed JSON?
  If the upstream API returns a 503? If two skills disagree on the
  same input?"*
- *"What's the smallest input that breaks this?"*
- *"What's the existing skill / tool that does something similar —
  and does this change behave the same way at the edges?"*

The agent will often find edge cases it didn't handle, propose
fixes, and (importantly) codify the edge cases as eval fixtures
or test cases. That codification is what stops the same edge case
regressing six months later when somebody else iterates on the
same skill.

**Author = editor; agent = typist with opinions.** Your job is
to know what *should* exist and to recognise when the draft has
landed. The agent's job is to type confidently, surface decisions,
and push back when your instruction is internally inconsistent.
Both jobs are essential — neither side runs the loop alone. When
the agent says *"this contradicts the rule in AGENTS.md line 47"*
or *"the eval case under `step-3-classify/` will fail with this
change"*, listen — that's the agent earning its seat.

**Where traditional programming languages enter the picture.** The
Python bridges under `tools/` are written in lower-level
languages with stronger machine-checked feedback than the English
layer gets. Both layers are code (see
[English as code](#english-as-code)); they differ in what *catches*
your mistakes — `pytest` / `ty` / `ruff` catch syntactic and type
bugs deterministically; the eval suite catches semantic regressions
in skill behaviour. The loop is the same — intent-first, iterate,
probe edges — but for the Python pieces the inner-loop
feedback is faster. When working on a Python bridge:

- Run `uv run pytest` *between every revision*, not just at the
  end. A failing test halfway through is information; a stack of
  failing tests at the end is a mess.
- `ty` errors are the agent's responsibility to diagnose, not
  yours — paste the error back into the conversation and let the
  agent reason about it.
- Resist the temptation to hand-edit the agent's code mid-loop.
  If something needs to change, *tell the agent what to change* —
  hand-edits desynchronise the agent's mental model from the
  actual file and the next iteration drifts.

**Concrete first moves.** The framework provides agent entry
points for the two most common authoring tasks:

- **New skill** — invoke [`/magpie-write-skill`](plugins/magpie-utilities/skills/write-skill/SKILL.md).
  The meta-skill walks you through the framework's skill shape
  (frontmatter, resources, placeholder convention, prompt-injection
  defences, privacy-LLM gate-check), scaffolds the directory, and
  validates the result via [`skill-and-tool-validator`](tools/skill-and-tool-validator/).
- **Modify an existing skill** — open the conversation with the
  skill's `SKILL.md` in context. State what behaviour should change
  and why; the agent will propose the diff plus the eval-case
  updates that go with it.
- **New tool bridge** — start from the contract doc (`tools/<system>/tool.md`
  or [`tools/mail-source/contract.md`](tools/mail-source/contract.md))
  and the closest existing bridge as a reference. Ask the agent to
  draft the subcommand surface first, then the implementation, then
  the README.
- **Documentation change** — quote the existing prose, state what
  feels wrong, let the agent propose a rewrite. Doc PRs are the
  fastest agentic loop in the repository.

**When the agent gets stuck or goes in circles**, the usual causes:
the intent is under-specified (restate it more sharply); the agent
is missing context from a file it didn't read (point at the file
explicitly); the change spans more than one concern (split the
work). Walking away for a minute and coming back with a fresh
opening prompt often beats forcing the existing conversation to
converge.

**The agent is not the reviewer.** Once you're happy with the
change, **you** are responsible for the PR — its scope, its
commit message, its description, and its correctness. CI, the
eval suite, and the human reviewer on the PR are the
verification layer. The agentic loop produces the artefact; the
PR review process verifies it. Both are necessary; neither
substitutes for the other.

## Running the dev loop

Every change should pass the hooks locally before you open a PR — CI
runs the same config. Run the tests only for what the branch changed:

```bash
prek run --all-files --skip workspace-pytest
prek run workspace-pytest --from-ref origin/main --to-ref HEAD
```

The hook set:

- **`doctoc`** — regenerates TOCs on every `.md` file (except
  skill `SKILL.md` files, which keep YAML frontmatter at the top,
  and skill-evals fixture/README files).
- **`pre-commit-hooks`** — `end-of-file-fixer`, `trailing-whitespace`,
  `mixed-line-ending`, `check-merge-conflict`, `detect-private-key`.
- **`markdownlint-cli2`** — flags structurally bad markdown
  (broken anchors via MD051, dangling link refs via MD053).
  Style choices are intentionally left alone.
- **`typos`** — fast spell-checker. Allowlist of project-specific
  terms (`CNA`, `Vulnogram`, `ponymail`, etc.) in `.typos.toml`.
- **`check-placeholders`** — local script at
  [`tools/dev/check-placeholders.sh`](tools/dev/check-placeholders.sh)
  that refuses hardcoded references like `apache/airflow` or
  `Apache Airflow` inside `skills/` or `tools/`. The
  framework convention is the `<PROJECT>` / `<tracker>` /
  `<upstream>` placeholder set.
- **Per-package Python checks** — `ruff check`, `ruff format --check`,
  `ty`, `pytest` against each `tools/*/` Python package, scoped
  to changes inside that package directory via the hook's `files:`
  pattern. `pytest` runs only for the packages with a changed file
  other than Markdown or a plugin manifest (also through a symlinked
  source) and the packages depending on them, the same selection as a
  pull request's `tests` workflow, on commit. A change to the
  root `pyproject.toml` or `uv.lock` is read by content: a dev-version bump
  runs no tests, and a lock change runs only the packages whose locked
  dependencies it touched. Each package's tests run in parallel
  (`pytest -n auto`, via `pytest-xdist`).
  `WORKSPACE_CHECK_DRY_RUN=1` lists the packages a run would test
  (`tools/dev/run-workspace-check.sh`).

Separate GitHub workflows:

- **Choosing the CI runner.** prek and pytest run on `ubuntu-latest`.
  A maintainer can label a pull request `ci-runner:<label>` to run them on another GitHub-hosted runner that `ci.yml` lists,
  such as `ci-runner:ubuntu-slim`, `ci-runner:ubuntu-24.04` or `ci-runner:ubuntu-24.04-arm`.
  The label applies from the next push, since labelling a pull request starts no run.
  On a multi-core runner the picked pytest members run in one job; on `ubuntu-slim` they are split into several.
  The first job, "Determine build params", runs on the same runner.
  `ci-runner:no-slim` keeps every job of the run off `ubuntu-slim`:
  it overrides `ci-runner:ubuntu-slim`,
  and moves the packaged-tools check and the CodeQL Actions analysis to `ubuntu-latest`, where `ci-ok` always runs.

- **`ci.yml`** — the pull-request CI. It calls `pre-commit.yml`
  (prek), `tests.yml` (pytest) and `codeql.yml` as reusable workflows,
  so the Actions UI nests their jobs under one run, and their checks
  are named `<caller job> / <job>`.
  Its `changes` job picks the pytest jobs and CodeQL analyses a pull request needs,
  and its `ci-ok` job, the one required check, passes only when all of them did.
  `main` gets no run per merge: `ci.yml`, `rat.yml` and `zizmor.yml` run on it four times a day instead (a canary),
  and `canary-report.yml` opens an issue when one of those runs fails.
  Release branches still run on every push.
- **`pre-commit.yml`** — runs prek in CI as two parallel jobs
  (the hooks; and the workspace type check with the link and Claude Code
  mod checks). Each runs in two shapes. On a pull
  request the hooks are scoped to the PR's own diff (`--from-ref` /
  `--to-ref`); on the canary of `main` they run `--all-files`. So a green PR check is not a
  whole-repo result — run `prek run --all-files --skip workspace-pytest`
  locally before you push.
- **`zizmor.yml`** — lints GitHub Actions workflows for known-bad
  patterns; runs on every PR. zizmor is declared in the root
  `pyproject.toml` dev group, so `uv run zizmor --config .zizmor.yml .`
  reproduces the CI run locally.
- **`bump-dev-version.yml`** — started by hand to move the dev stamp in a pull request. See
  [Bumping the dev version](#bumping-the-dev-version) below.
- **`automatic-backport.yml`** and **`backport-commit.yml`** — open the backport pull requests of a merged PR.
  See [Release branches and backports](#release-branches-and-backports) below.
- **`dispatch-pr-ci.yml`** — called by the workflows above to start the required checks of the PRs they open
  ([How the PR gets its checks](#how-the-pr-gets-its-checks)).
The link check ([lychee](https://lychee.cli.rs/)) is **not** a
separate workflow — it runs as the `lychee` hook inside the
`pre-commit.yml` workflow above (over the whole tree on every event,
pull request and `main` alike), and so is part of the required
`ci-ok` status check. It is a **hard gate**: a
single broken internal link or dead `#anchor` fragment fails `prek`
and blocks merge. It runs offline, so external URLs are not checked. The hook is
`language: rust`, so prek installs lychee itself — `prek run lychee`
locally (no separate lychee install needed) catches the same errors
before you push.

To run a single Python package's tests directly:

```bash
cd tools/skill-and-tool-validator
uv run pytest
```

To run a tool's command-line entry point directly:

```bash
ISSUE_TRACKER_URL=https://issues.apache.org/jira \
  uv run --project tools/jira jira-bridge projects
```

To run skill-evals for one skill:

```bash
PYTHONPATH=tools/skill-evals/src sh plugins/magpie-setup/launcher/magpie-python -m skill_evals.runner \
    tools/skill-evals/evals/security-issue-import/
```

See [`tools/skill-evals/README.md`](tools/skill-evals/README.md)
for the full eval invocation surface (single step, single case,
agent self-eval mode).

## Bumping the dev version

Between releases every manifest carries `<next version>.dev<YYYYMMDDHHMM>`, and
that stamp has to **move** for anything to reach adopters: the
marketplace is served straight from `main`, and `claude plugin update`
compares version strings rather than commit SHAs. While the suffix sits
still, an adopter running that command is told they are already current
however far behind they are. `docs/setup/marketplace.md` covers *when*
a bump is wanted; this section covers the machinery.

**Sync the specs first.** A dev bump is what carries merged work to adopters, so the
specs in [`tools/spec-loop/specs/`](tools/spec-loop/specs/) must describe it before the
bump goes out. Check `tools/spec-loop/.last-sync` against the `main` tip; if it is
behind, run `tools/spec-loop/loop.sh update` (or update the affected specs and
`.last-sync` by hand for a small gap) and merge that `sync-specs` PR before
starting the workflow. The workflow cannot do this itself: the sync needs an agent.
In an interactive session, `/magpie-utilities:pre-release-sweep areas:A` does the
same sync and publishes the PR through the vetted operations, so it also works under
the [secure setup](docs/setup/secure-agent-setup.md), where `loop.sh` stops at a local
commit for you to push.

Start it from the Actions tab — **bump dev version** -> *Run workflow*.
There is no automatic trigger: whether a bump is wanted is a judgement,
not something a merge can decide. `workflow_dispatch` is restricted by
GitHub to accounts with write access, so the button is committers-only
without the workflow checking anything itself.

![The repository's Actions tab with "bump dev version" selected in the
workflow sidebar. The run list is headed "This workflow has a
workflow_dispatch event trigger", and a red arrow points to the **Run
workflow** button at its right. The button's dropdown is open, showing
"Use workflow from" with **Branch: main** selected; a second red arrow
points to the green **Run workflow** button that confirms it. Below, a
completed run — "bump dev version #4: Manually run by potiuk" on `main`
— carries a green tick and a duration of 5m
37s.](assets/bump-dev-version-run.png)

Set *Use workflow from* to `main` (or the target `vX-Y-test` release
integration branch). The workflow refuses any other branch or tag, cuts
the candidate branch from the dispatched ref, and opens the pull request
against that same branch.

One run is four jobs:

```text
prepare ──> open-pr ──> dispatch-checks   PR, with its checks started
        └─> cleanup   (only when no PR was opened)
```

- **`prepare`** runs the three documented steps —
  [`bump-dev-version.py`](tools/dev/bump-dev-version.py), then
  `check-family-plugins.py --fix` and `uv lock` — then
  [`refresh-reconciled-stamp.py`](tools/dev/refresh-reconciled-stamp.py),
  which moves this checkout's `reconciled:` stamp in `.apache-magpie.lock`
  to the new version with every skill at its current surface hash, except
  the declined ones listed in
  [`reconciled-stamp-excluded.txt`](tools/dev/reconciled-stamp-excluded.txt). It commits the result
  onto a branch. The commit is made through GitHub's API by
  [`gh-signed-commit.py`](tools/dev/gh-signed-commit.py) rather than
  `git commit`, so it comes back signed by GitHub and shows as
  **Verified** with no key material anywhere in CI. Whoever pressed the
  button is credited as `Co-Authored-By`.
- **`open-pr`** opens that branch as a pull request, ready for review.
- **`dispatch-checks`** starts the PR's required checks (see below).
- **`cleanup`** deletes the branch if `prepare` or `open-pr` failed, so a bad run leaves
  nothing behind.

**The workflow runs no checks of its own.** It briefly called
`pre-commit.yml`, `tests.yml`, `rat.yml` and `zizmor.yml` against the
candidate before opening the PR, which was a second copy of the suite the
pull request already runs. One run of the
gate is enough, and the run worth having is the one attached to the
commit being merged — the checks a reviewer sees on the PR, not checks
buried in a dispatch log.

### How the PR gets its checks

GitHub holds the `pull_request` runs of a pull request that `GITHUB_TOKEN` opens for approval.
A pull request opened by a workflow therefore starts no checks of its own;
left alone it would sit forever on *"N of N required status checks are expected"*.

That token may start a `workflow_dispatch` run.
So [`dispatch-pr-ci.yml`](.github/workflows/dispatch-pr-ci.yml), which `dispatch-checks` calls, dispatches every workflow behind a required check on the PR branch:
`ci.yml` (which calls the prek, tests and CodeQL workflows), `rat.yml`, `zizmor.yml` and `skill-size.yml`.
GitHub attaches a dispatched run's checks to no pull request,
so each of those workflows ends with a `report` job that posts its result as commit statuses under the required checks' names,
through [`dispatch-statuses.yml`](.github/workflows/dispatch-statuses.yml).
A status belongs to the commit, so the PR sees it,
and the required checks are not pinned to the GitHub Actions app, so the status satisfies them.
Until a run reports, its checks show on the PR as `pending`:
`dispatch-pr-ci.yml` posts them as soon as it dispatches the run, so the PR never looks green while checks are still running.
Each first links to the run, then to its job once the run has planned it
(for a check named `<group> / <job>`, the first job of its group, where the work runs).
It then deletes the held `pull_request` runs, so there is nothing to approve, and the PR opens ready for review.
It also comments on the PR with a link to each dispatched run, so the checks can be followed while they run.
`skill-size` is dispatched only when the PR changes a skill or agent-instruction file (`SKILL.md`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`);
otherwise, the usual case for a bump, it posts that status itself, since there is nothing to measure.
When a dispatch fails, the held runs are kept, for a maintainer to approve instead.
[`bump-hook-npm-pins.yml`](.github/workflows/bump-hook-npm-pins.yml) calls it for its PR on every update,
and [`backport-commit.yml`](.github/workflows/backport-commit.yml) for each backport PR.

The PR used to open as a draft, so that pressing *Ready for review* raised the real event that started the checks.
On GitHub's redesigned pull request page that button sits next to *Approve workflows*:
pressing both started two runs, and the one the concurrency group cancelled left its required checks failed.

Any draft PR in this repo still starts its checks when it is marked ready:
`ci.yml`, `rat.yml`, `zizmor.yml` and `skill-size.yml` list `ready_for_review`, which is not in the default set.

Reviewing a bump PR is quick. Outside `.apache-magpie.lock`, every
changed line should be the version string and nothing else. Inside it,
the `reconciled:` block moves too: its `at:` date, and the `sha256`
surface hash of each skill whose surface changed since the previous
stamp (the `refresh-reconciled-stamp.py` step above).

```bash
git fetch origin main <branch>
git diff --stat origin/main...origin/<branch>
# Every file but the lock: only the version string changes.
git diff origin/main...origin/<branch> -- . ':!.apache-magpie.lock' \
    | grep '^[-+]' | grep -v '^[-+][-+][-+]' \
    | grep -v 'dev[0-9]\{12\}'    # should print nothing
# The lock: only the reconciled date and skill surface hashes change.
git diff origin/main...origin/<branch> -- .apache-magpie.lock \
    | grep '^[-+]' | grep -v '^[-+][-+][-+]' \
    | grep -Ev 'dev[0-9]{12}|^[-+] +at: +[0-9]{4}-[0-9]{2}-[0-9]{2}$|^[-+] +[a-z0-9-]+: +sha256:[0-9a-f]{16}$'    # should print nothing
```

The three dots compare the branch with the commit it left `main` from,
so work that landed on `main` after the bump does not show up as a
change.

## Opening a pull request

- **Base branch:** `main` by default. New features, refactors,
  documentation, and bug fixes all land on `main` first (see
  [Release branches and backports](#release-branches-and-backports) for
  when a PR targets `vX-Y-test` or promotes to `vX-Y-stable`).
- **Scope:** one concern per PR. A skill change, a tool-adapter
  addition, and a doc update land as separate PRs.
- **Commit message:** Conventional Commits style — `feat(skills): …`,
  `fix(tools/github): …`, `docs(rfcs): …`, `chore(deps): …`, etc.
  Imperative-present subject, ≤72 chars, plain prose body
  explaining *why*. Pass via HEREDOC to preserve formatting:

  ```bash
  git commit -m "$(cat <<'EOF'
  feat(tools/foo): add bar capability

  Why: skills X and Y need a way to do Z; previously they shelled
  out to a one-off snippet that didn't survive a sandbox change.

  EOF
  )"
  ```

- **PR description:** one `## Summary` section (1–3 bullets of
  *what changed and why*) and one `## Test plan` section (how you
  verified). The `gh pr create` template in this repo matches.
- **CI gates:** `prek run --all-files`, `zizmor`, `lychee`,
  the `rat` licence-header check, and every pytest job and CodeQL analysis gathered by `ci-ok`
  must pass.
  All gates run automatically on every PR.
- **Reviews:** at least one approval from a repo collaborator. Any
  change that edits [`AGENTS.md`](AGENTS.md), an RFC, or a skill
  file should get an extra set of eyes because those ripple into
  every future sync.
- **Rebase + prek before push.** Hooks auto-fix many issues; CI
  rejects unfixed. Standard incantation:

  ```bash
  git fetch origin main
  git rebase origin/main
  prek run --all-files --skip workspace-pytest
  prek run workspace-pytest --from-ref origin/main --to-ref HEAD
  git push
  ```

### Release branches and backports

Each supported release line (`0.9`, `1.0`, …) has a `vX-Y-test`
integration branch and a `vX-Y-stable` release branch (see
[`release-trains.md`](.apache-magpie-overrides/release-trains.md#release-branches-currently-in-flight)):

| Target branch | What goes here | Who opens / how it merges |
|---|---|---|
| `main` | Every new feature, refactor, doc update, and bug fix. Changes always land here first unless they only make sense on a release line. | Contributors via PR; requires committer approval (RTC) and green CI. |
| `vX-Y-test` (e.g. `v0-9-test`) | Cherry-pick backports (`git cherry-pick -x`) of fixes already merged to `main`, plus line-only release preparation (`CHANGELOG`, version stamps, release metadata). | The backport sync PR ([`release-backport-sync`](plugins/magpie-release-management/skills/backport-sync/SKILL.md)) lands by a committer's fast-forward to its head once its CI is green, so every picked commit stays. Committers may bypass the branch's pull-request rule only for that fast-forward to a sync PR's head whose required checks are green (`git-fast-forward-pr`); never push other commits to `vX-Y-test` directly. A label-driven backport PR lands by squash, and line-only release preparation goes through a PR. |
| `vX-Y-stable` (e.g. `v0-9-stable`) | Only tested, reviewed snapshots promoted from `vX-Y-test`. Never open feature or fix PRs directly against `vX-Y-stable`. | Release Manager opens a promotion PR from `vX-Y-test` -> `vX-Y-stable`, gets a second PMC member's approval, and fast-forwards `vX-Y-stable` to its head (a push committers may make past the pull-request rule only; see `.asf.yaml`). |

**Backporting a fix from `main`:**

1. Land and review the fix on `main` first.
2. Give the PR the milestone of the release it should ship in (`0.9.0` for the `0.9.x` line).
   The milestone marks a change for a line, and is the one thing to set.
3. The [`release-backport-sync`](plugins/magpie-release-management/skills/backport-sync/SKILL.md) skill brings every merged PR of that milestone to `vX-Y-test`
   in one sync PR, one `git cherry-pick -x` commit per change, and a committer fast-forwards the branch to its head once CI is green.
   Run it periodically and always before a release, as `release-prepare prep` starts with one.
   A fast-forward, not a button merge, keeps each pick traceable to its PR on `main`.
   The `fast-forward-only` status stays pending on a sync PR, and on a promotion PR, to say so: never merge either with the button.
4. For a change that cannot wait for the next sync, apply the `backport-to-vX-Y-test` label (for example `backport-to-v0-9-test`) and note the reason on the PR.
   When the PR merges to `main`,
   [`automatic-backport.yml`](.github/workflows/automatic-backport.yml) cherry-picks the squash
   commit onto `vX-Y-test` (`git cherry-pick -x`), once per label, and opens a PR
   against `vX-Y-test` that links the original, with its required checks started.
   The backport PR gets the milestone of the version `vX-Y-test` releases next:
   its `project.version` without the `.dev` suffix (`0.9.1.dev…` → `0.9.1`).
   After each release of a line, the release manager moves `vX-Y-test` to the next patch's dev version
   ([`release-announce-draft` override](.apache-magpie-overrides/release-announce-draft.md)),
   so later backports land in the next milestone.
   Review and merge it like any other PR; the next sync replaces it.
   A label added after the merge needs the **backport commit** workflow, run by a committer from the Actions tab
   with the commit SHA and the target branch.
   When the pick does not apply cleanly, the original PR gets a comment with the commands to backport it by hand.

### Stacking dependent pull requests

The rule the agent instructions in [`AGENTS.md`](AGENTS.md#commit-and-pr-conventions) point to before one change is split into several PRs that build on each other.

- **Stack a series of dependent PRs with GitHub's stacked PRs — only with write access to `<upstream>`.**
  A stacked PR's base is the previous PR's branch, and a PR can only target a branch in the repository
  it is opened against, so every branch of a stack must be pushed to `<upstream>` itself, never to a fork.
  When one change is split into several PRs that each build on the previous one:
  - Check write access with a plain `gh api repos/<upstream> --jq .permissions.push`.
  - **`true`:** check for the [`github/gh-stack`](https://gh.io/stacks) extension with a plain `gh extension list`;
    if it is missing, suggest the user install it themselves with `! gh extension install github/gh-stack` —
    the secure setup denies extension installs from the agent, and installing one is the user's call.
    Push every branch of the stack to `<upstream>` (its URL, not the fork's remote),
    create each PR from its approved body file with `gh pr create --repo <upstream> --base <previous branch> --web`,
    then join them bottom to top with `gh stack link --remote <upstream URL> <bottom-PR> … <top-PR>`.
  - **Anything else:** do not suggest the extension. Push the branches to the fork and open each PR
    against `<upstream>`'s default branch, one at a time or with a *"Depends on #N"* line naming the PR below it.
  Never use `gh stack submit --auto`, or let `gh stack link` create a PR for a bare branch:
  both post auto-generated titles and bodies nobody approved.
  If the repository does not have stacks enabled, the base-chained PRs still work; say so and carry on.

## Your first contribution

Good entry points, in rough order of ramp-up cost:

1. **Pick a [`good first issue`](https://github.com/apache/magpie/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).**
   The label link above is always current, and the backlog is
   substantial. Two broad clusters recur:
   - **Tool / adapter bridges** — JIRA write path, Bugzilla, IMAP / mbox
     concrete wiring, GitLab, Discourse, Zulip,
     Matrix, Forgejo, OSV.dev, Pagure.
   - **Agent-CLI harness adapters** — Codex, Antigravity, Pi, local-LLM, Cursor,
     Aider, gh-copilot, Goose, Amazon Q, Junie, OpenHands.

   Before you start work, please leave a comment on the issue so a
   maintainer can assign it to you. That keeps two people from working
   on the same issue at the same time.

   Each issue is self-contained: tool location, suggested
   capabilities, why-useful context, references to existing tools
   to mirror the shape of.

2. **Documentation improvements.** Read a skill or a doc, find a
   gap or a stale reference, fix it. The `docs/setup/`,
   `docs/security/`, and `docs/pr-management/` trees are all
   actively curated and welcome refinement.
   The `lychee` hook in the `pre-commit` workflow checks in-repo links and heading anchors on every pull request and on the canary of `main`,
   but it runs offline and never fetches external URLs.
   Finding and fixing a dead external link by hand is therefore high-value work.

3. **Eval fixtures.** [`tools/skill-evals/evals/`](tools/skill-evals/evals/)
   has 1000+ cases across all skills, but every skill could use more
   edge cases.
   A new case is a `case-N-<name>/` directory under a step's `fixtures/`, holding `report.md` (the mock tool output the model reads) and `expected.json` (the ground truth it must produce), plus an optional `case-meta.json` for runner tags.
   Describe the scenario in the skill's per-suite `README.md`, one level up.
   Lower friction than skill code changes — no model behaviour
   change, just better test coverage. See
   [`tools/skill-evals/README.md`](tools/skill-evals/README.md)
   for the fixture format.

4. **A new skill via [`/magpie-write-skill`](plugins/magpie-utilities/skills/write-skill/SKILL.md).**
   The meta-skill walks you through the framework's skill shape
   (frontmatter, resources, placeholder convention, prompt-injection
   defences, privacy-LLM gate-check) and validates via
   [`skill-and-tool-validator`](tools/skill-and-tool-validator/). The scaffold puts
   you in the right shape from the start.

5. **A tool-bridge implementation** (the hardest of these but the
   most rewarding for a first contribution if you're comfortable
   with API design). Pick a `tool/*` stub or a `good first issue`
   bridge, follow the contract in `tools/<system>/tool.md` (or for
   mail backends, [`tools/mail-source/contract.md`](tools/mail-source/contract.md)),
   land a Python implementation, document the adapter
   surface variables, and add eval cases for any new skill steps
   that depend on it.

If you're not sure which is the right fit, open a draft issue
describing what you want to try and a maintainer will route you.

## Confidentiality

This repository (`apache/magpie`) is **public**. The
confidentiality rules in AGENTS.md primarily apply to **adopters'
own tracker repositories**, which are private (security tracker
contents must never appear on a public surface). But contributors
to this framework repo should still know the rules — most skills
deal with mail / tracker contents at runtime, and skill prose can
inadvertently leak information shape.

Practical rules for *this* repo:

- **Never paste real reporter PII into a fixture, eval case, or
  doc example.** Use synthetic names and synthetic emails — the
  existing fixtures all do.
- **Never paste a real security tracker URL or `#NNN` reference
  into a skill or doc.** Use `<tracker>#NNN` or a synthetic
  placeholder.
- **Never paste real CVE allocation tool URLs that leak
  pre-publication CVE IDs.** Use `<cve-allocate-url>` or the
  redacted variant.
- **Reporter-supplied CVSS scores are informational only** — never
  treat them as authoritative in skill prose. Full rationale in
  [`AGENTS.md`](AGENTS.md).
- **Per-user config (`user.md`)** stays in adopter repos,
  gitignored. It never lives here.

Anything you're unsure about, ask in the PR description or open a
draft and tag a maintainer.

## Authoritative references

When this file and a layer-specific doc disagree, the
layer-specific doc wins. Re-read it first:

- [`MISSION.md`](MISSION.md) — establishment proposal; the *why*.
- [`README.md`](README.md) — framework overview and adoption
  entry point.
- [`AGENTS.md`](AGENTS.md) — editorial and confidentiality rules.
- [`docs/rfcs/RFC-AI-0004.md`](docs/rfcs/RFC-AI-0004.md) — the six
  principles that govern every change.
- [`docs/rfcs/`](docs/rfcs/) — full RFC set.
- [`docs/setup/`](docs/setup/) — adoption, sandbox, privacy-LLM,
  override workflow.
- [`skills/<name>/SKILL.md`](skills/) — the
  workflow each skill enforces.
- [`tools/<name>/`](tools/) — per-tool adapter contracts.
- [`tools/skill-evals/README.md`](tools/skill-evals/README.md) —
  the eval harness and fixture format.
- [`tools/skill-and-tool-validator/README.md`](tools/skill-and-tool-validator/README.md) —
  the SKILL.md validation contract.
