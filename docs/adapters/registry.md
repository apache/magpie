<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Adapter registry](#adapter-registry)
  - [In-tree tool adapters](#in-tree-tool-adapters)
  - [In-tree organizations](#in-tree-organizations)
  - [Community / external adapters](#community--external-adapters)
    - [Adding an external adapter to this index](#adding-an-external-adapter-to-this-index)
  - [See also](#see-also)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Adapter registry

A **discovery** index of the [tool adapters](../vendor-neutrality.md#tool-adapters)
and [organizations](../../organizations/README.md) Magpie knows about —
the ones that ship in-tree, the open extension points, and links to
**community-maintained adapters defined elsewhere**.

> **Discovery, never installation.** Per
> [`PRINCIPLES.md` §14](../../PRINCIPLES.md#14-one-easy-install-that-upgrades-and-reconciles-never-vendored-copies),
> this page is an index, not a package manager. Nothing here is
> auto-fetched. To use an adapter you wire it in deliberately — point
> your `<project-config>/project.md` (or `organizations/<org>/`) at it,
> exactly as you would a built-in one. An external link is a pointer for
> humans to evaluate, not a supply-chain hook.
>
> This applies to the *adapter/organization* index on this page. Skills
> are different: §14 permits **installing** a skill or skill-family from a
> **trusted** external source — pinned, verified, and adopter-vouched.
> That mechanism and its own discovery index live under
> [`docs/skill-sources/`](../skill-sources/README.md).

To author a new adapter, see [`authoring.md`](authoring.md).

## In-tree tool adapters

Each capability contract under `tools/<contract>/` enumerates the
adapters that fulfil it. Shipping = a working adapter in the tree;
extension point = a documented, labelled slot with a tracking issue.

| Capability contract | Shipping adapter(s) | Extension points (tracked) |
|---|---|---|
| [`tools/cve-tool`](../../tools/cve-tool/) | [`cve-tool-vulnogram`](../../tools/cve-tool-vulnogram/) (ASF) | MITRE form, CVE.org direct, GHSA |
| [`tools/mail-archive`](../../tools/mail-archive/) | [`ponymail`](../../tools/ponymail/) (ASF), [`gmail`](../../tools/gmail/), [`sourcehut`](../../tools/sourcehut/), [`github-discussions`](../../tools/mail-archive-github-discussions/) (all five verbs), [`discourse`](../../tools/discourse/) `partial` topic reads, category activity lists and full-text search (not a complete/selectable backend) | Hyperkitty, remaining Discourse coverage [#307](https://github.com/apache/magpie/issues/307), Google Groups |
| [`tools/mail-source`](../../tools/mail-source/) | mbox, IMAP, [`mailman3`](../../tools/mail-source/mailman3/), [`gmail`](../../tools/gmail/), [`maildir`](../../tools/maildir/), [`ponymail`](../../tools/ponymail/) (ASF) | — |
| [`tools/forwarder-relay`](../../tools/forwarder-relay/) | ASF-security ([`tools/gmail/asf-relay.md`](../../tools/gmail/asf-relay.md)) | huntr.com, HackerOne, GHSA relay |
| [`tools/security-model`](../../tools/security-model/) | [`security-model-built-in`](../../tools/security-model-built-in/) (rubric by URL), [`security-model-alpha-omega`](../../tools/security-model-alpha-omega/) | Threagile (partial, pending its 1.0.0); pytm and OWASP Threat Dragon as `export` targets |
| [`tools/scan-format`](../../tools/scan-format/) | ASVS | other scanner formats |
| [`tools/report-store`](../../tools/report-store/) | local file, GitHub wiki ([`vetted-ops`](../../tools/vetted-ops/)), secret gist | other private stores |
| [`tools/vcs`](../../tools/vcs/) | Git, Mercurial, Fossil, Subversion, Jujutsu | Perforce [\#605](https://github.com/apache/magpie/issues/605) |
| Forge / tracker | [`github`](../../tools/github/), [`forgejo`](../../tools/forgejo/) `partial` foundation, [`jira`](../../tools/jira/), [`bitbucket`](../../tools/bitbucket/) `partial` foundation, [`sourcehut`](../../tools/sourcehut/), [`fossil`](../../tools/fossil/), [`gitlab`](../../tools/gitlab/) `partial` foundation | Forgejo/Gitea [\#310](https://github.com/apache/magpie/issues/310), Pagure [\#312](https://github.com/apache/magpie/issues/312), deeper Bitbucket/Jira coverage [\#606](https://github.com/apache/magpie/issues/606), GitLab [\#305](https://github.com/apache/magpie/issues/305), Bugzilla [\#302](https://github.com/apache/magpie/issues/302) |
| [`tools/chat`](../../tools/chat/) | [`chat-slack`](../../tools/chat-slack/), [`chat-discord`](../../tools/chat-discord/) | Matrix [\#309](https://github.com/apache/magpie/issues/309), Zulip [\#308](https://github.com/apache/magpie/issues/308) |
| Agent harness | All harnesses use the [vetted-operations contract](harnesses/vetted-operations.md) for forge, tracker, workflow, and publication actions. Claude Code, [Codex](harnesses/codex.md) `experimental` ([#313](https://github.com/apache/magpie/issues/313)), [Antigravity](harnesses/antigravity.md) `experimental` ([#314](https://github.com/apache/magpie/issues/314)), [Local LLM (Ollama / llama.cpp / vLLM)](harnesses/local-llm.md) ([#315](https://github.com/apache/magpie/issues/315)), [Cursor](harnesses/cursor.md) ([#316](https://github.com/apache/magpie/issues/316)), [Goose](harnesses/goose.md) `experimental` ([#319](https://github.com/apache/magpie/issues/319)), [Aider](harnesses/aider.md) `guide only` ([#317](https://github.com/apache/magpie/issues/317)), [GitHub Copilot](harnesses/copilot.md) `guide only` ([#318](https://github.com/apache/magpie/issues/318)), [JetBrains Junie](harnesses/junie.md) `action guard` ([#321](https://github.com/apache/magpie/issues/321)), [Grok](harnesses/grok.md) `reviewer backend + action guard + spec-loop` ([#1416](https://github.com/apache/magpie/issues/1416)), [Pi](harnesses/pi.md) `experimental`, [Freehand](harnesses/freehand.md) `action guard + spec-loop` ([#3004](https://github.com/apache/magpie/issues/3004)) | Amazon Q [#320](https://github.com/apache/magpie/issues/320)–OpenHands [#322](https://github.com/apache/magpie/issues/322) |
| Security cross-ref | [`tools/osv`](../../tools/osv/), [`tools/ghsa`](../../tools/ghsa/) | — |
| [`tools/typed-decision`](../../tools/typed-decision/) | TypeSafe Jev API, in-tree local provider (Ollama / llama.cpp / vLLM) ([#1431](https://github.com/apache/magpie/issues/1431)) | — |
| [`tools/people`](../../tools/people/) | [`github`](../../tools/github/), [`jira`](../../tools/jira/) (profile lookup) | GitLab, Forgejo, Bitbucket |
| [`tools/tracker`](../../tools/tracker/) (activity queries) | [`github`](../../tools/github/), [`jira`](../../tools/jira/), [`forgejo`](../../tools/forgejo/issue-activity.md) (REST recipes) | GitLab, Bitbucket |

## In-tree organizations

| Organization | Directory |
|---|---|
| Apache Software Foundation | [`organizations/ASF/`](../../organizations/ASF/) |
| Independent (no formal governing body) | [`organizations/independent/`](../../organizations/independent/) |

## Community / external adapters

Adapters maintained **outside** this repository — kept in their authors'
own repos and linked here for discovery. An adopter wires one in by
pointing their config at it (see the discovery-not-installation note
above); the framework never fetches them.

| Adapter | Capability / org | Maintainer | Link | Notes |
|---|---|---|---|---|
| *(none listed yet)* | | | | Open a PR to add a row — see below. |

### Adding an external adapter to this index

Open a PR against `apache/magpie` that adds one row to the table above
with: the adapter name, the capability contract (or organization) it
implements, the maintainer, a link to its repository, and a one-line
note. Listing here is **editorial discovery only** — it makes no
guarantee about the adapter and triggers no install. Adapters you would
rather contribute into the tree itself follow [`authoring.md`](authoring.md)
instead.

## See also

- [`docs/extending.md`](../extending.md) — the full extension model (what / where / who).
- [`docs/vendor-neutrality.md`](../vendor-neutrality.md) — how tool adapters and organizations deliver neutrality.
- [`authoring.md`](authoring.md) — authoring your own adapter.
- [`organizations/README.md`](../../organizations/README.md) — the organization entity.
