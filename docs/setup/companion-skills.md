<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Companion skill packages](#companion-skill-packages)
  - [Aikido Security](#aikido-security)
  - [Claude Security](#claude-security)
  - [Code Review](#code-review)
  - [roborev](#roborev)
  - [Superpowers](#superpowers)
  - [Alpha-Omega threat model](#alpha-omega-threat-model)
  - [Adding to this page](#adding-to-this-page)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- BEGIN generated: companion-skills (tools/dev/check-companion-skills.py --fix) -->

# Companion skill packages

Magpie ships skills for maintaining a project. Some of the things a
maintainer wants next are not maintenance — scanning your own code for
vulnerabilities, or having a method for thinking through a change before
writing it — and other people have built those well. This page names them.

**None of them is a dependency.** Every Magpie family works with none of these
installed. Magpie bundles no third-party skill, fetches none automatically,
and takes no position on which vendor you should prefer; each entry says
whose it is and which agents can run it, so the choice stays yours.

Where a package exists for only one agent, that is stated rather than
smoothed over. A recommendation you cannot act on is worse than none.

## [Aikido Security](https://www.aikido.dev/)

**Vendor:** Aikido · **Pairs with:** `repo-health`, `security`

SAST, secrets and infrastructure-as-code scanning surfaced in the session.

**Claude Code**

```text
/plugin install aikido
```

Not available on OpenAI Codex CLI, VS Code / GitHub Copilot, Google Antigravity, Cursor, OpenCode, Kiro CLI.

## [Claude Security](https://code.claude.com/docs/en/claude-security)

**Vendor:** Anthropic · **Pairs with:** `repo-health`, `security`

A multi-agent vulnerability scan of your own repository, run inside the session; each finding carries a severity, a CWE category and reproduction steps, and the ones you pick become patch files you review before applying.

Claude Code only: it drives subagents and a scan workflow that Agent Plugins 1.0 has no component for. Listed with its harness named rather than presented as the answer for everyone.

**Claude Code**

```text
/plugin install claude-security
```

Not available on OpenAI Codex CLI, VS Code / GitHub Copilot, Google Antigravity, Cursor, OpenCode, Kiro CLI.

## [Code Review](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/code-review)

**Vendor:** Anthropic · **Pairs with:** `pairing`, `pr-management`

Automated pull-request review through several specialised agents, scored by confidence.

**Claude Code**

```text
/plugin install code-review
```

Not available on OpenAI Codex CLI, VS Code / GitHub Copilot, Google Antigravity, Cursor, OpenCode, Kiro CLI.

## [roborev](https://roborev.io)

**Vendor:** Kenn Software (community, MIT) · **Pairs with:** `pairing`, `pr-management`

A local CLI and daemon that reviews every commit in the background with the coding agent you already use, and feeds the findings back for a fix-and-re-review loop before you push.

On Claude Code under Magpie's secure agent setup, roborev cannot read ~/.roborev/ and fails on every call; Step B of setup-isolated-setup-install wires the exclusion and the prompt that keep it safe outside the sandbox, and Step B.2 optionally lets its post-commit hook review the agent's own commits. Without Homebrew, see https://roborev.io/docs/installation/ for the other installers.

**Claude Code**

```text
brew install kenn-io/tap/roborev
roborev skills install
```

**OpenAI Codex CLI**

```text
brew install kenn-io/tap/roborev
roborev skills install
```

**VS Code / GitHub Copilot**

```text
brew install kenn-io/tap/roborev
roborev skills install
```

**Google Antigravity**

```text
brew install kenn-io/tap/roborev
roborev skills install
```

**Cursor**

```text
brew install kenn-io/tap/roborev
roborev skills install
```

Not available on OpenCode, Kiro CLI.

## [Superpowers](https://github.com/obra/superpowers)

**Vendor:** obra (community) · **Pairs with:** `pairing`, `utilities`

A skills library and development methodology: brainstorming, plan writing, subagent-driven execution, systematic debugging.

Ships a plugin manifest per harness and one shared skills/ tree, the same shape Magpie uses, so it is not a Claude Code-only package.

**Claude Code**

First point Claude Code at the marketplace this package is published in. It is **not** Magpie's — adding it is a trust decision, so it is a step of its own:

```text
/plugin marketplace add obra/superpowers-marketplace
```

Then:

```text
/plugin install superpowers@superpowers-marketplace
```

**OpenAI Codex CLI**

First point OpenAI Codex CLI at the marketplace this package is published in. It is **not** Magpie's — adding it is a trust decision, so it is a step of its own:

```text
codex plugin marketplace add obra/superpowers-marketplace
```

Then:

```text
codex plugin add superpowers@superpowers-marketplace
```

**VS Code / GitHub Copilot**

```text
install from github.com/obra/superpowers
```

**Google Antigravity**

```text
agy plugin install https://github.com/obra/superpowers
```

**Cursor**

```text
install from github.com/obra/superpowers through Cursor's plugin flow
```

**OpenCode**

```text
clone the skills you want into .opencode/skills/ from github.com/obra/superpowers
```

Not available on Kiro CLI.

## [Alpha-Omega threat model](https://github.com/alpha-omega-security/threat-model)

**Vendor:** Alpha-Omega · **Pairs with:** `security`

The skill set behind the threat-model rubric: recon, surface, interview, authoring, backtest, sidecar and triage, producing a model in the §1.1–§1.19 structure.

The one companion Magpie recommends outright, as a deliberate exception to the neutrality above: the security family's model skills are built on this rubric, so a model is only as current as the copy installed. Claude Code only, installed at user scope so every project's model is measured against the same copy. The security family's pre-flight reminds when it is missing, behind its marketplace, or newer than the rubric a model records.

**Claude Code**

First point Claude Code at the marketplace this package is published in. It is **not** Magpie's — adding it is a trust decision, so it is a step of its own:

```text
/plugin marketplace add alpha-omega-security/threat-model
```

Then:

```text
/plugin install threat-model@threat-model
```

Not available on OpenAI Codex CLI, VS Code / GitHub Copilot, Google Antigravity, Cursor, OpenCode, Kiro CLI.

## Adding to this page

The source is [`tools/dev/companion-skills.json`](../../tools/dev/companion-skills.json),
whose header carries the rules an entry has to meet — chiefly that it can say
what it adds to a *named* Magpie family, and that it lists every agent it runs
on with that agent's own install command. Run
`magpie-python tools/dev/check-companion-skills.py --fix` to regenerate this page and
the blocks in the family install pages.

<!-- END generated: companion-skills -->
