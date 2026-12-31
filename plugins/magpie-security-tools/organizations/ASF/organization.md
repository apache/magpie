<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Apache Software Foundation — organization](#apache-software-foundation--organization)
  - [Organization identity](#organization-identity)
  - [Governance vocabulary](#governance-vocabulary)
  - [CVE authority](#cve-authority)
  - [Governance gate](#governance-gate)
  - [Security inbox](#security-inbox)
  - [Forwarders](#forwarders)
  - [Mail provider](#mail-provider)
  - [Archive system](#archive-system)
  - [Inference endpoint](#inference-endpoint)
  - [Project metadata](#project-metadata)
  - [Release process](#release-process)
  - [Roster](#roster)
  - [Tracker conventions](#tracker-conventions)
  - [Contributor activity](#contributor-activity)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Apache Software Foundation — organization

The **ASF organization**: the default governance vocabulary,
backend selections, and infrastructure values shared by every Apache
project that adopts Magpie. A project under the ASF sets
`organization: ASF` in [`<project-config>/project.md`](https://github.com/apache/magpie/blob/main/plugins/magpie-setup/templates/project.md)
and inherits everything below; it overrides a key only where it genuinely
differs (and supplies its own per-project values — security list address,
scope labels, product name, roster — which are *not* org-level and stay in
`project.md`).

Resolution: `project.md` → **this file** → framework default. See
[`organizations/README.md`](https://github.com/apache/magpie/blob/main/organizations/README.md) and
[`AGENTS.md`](https://github.com/apache/magpie/blob/main/AGENTS.md#configuration-resolution-order).

The adapter contracts these blocks bind to live under
[`tools/cve-tool/`](https://github.com/apache/magpie/blob/main/tools/cve-tool),
[`tools/mail-archive/`](https://github.com/apache/magpie/blob/main/tools/mail-archive),
[`tools/forwarder-relay/`](https://github.com/apache/magpie/blob/main/tools/forwarder-relay), and
[`tools/mail-source/`](https://github.com/apache/magpie/blob/main/tools/mail-source); the shipping ASF
backends are [`tools/cve-tool-vulnogram/`](https://github.com/apache/magpie/blob/main/tools/cve-tool-vulnogram),
[`tools/ponymail/`](https://github.com/apache/magpie/blob/main/tools/ponymail),
[`tools/apache-projects/`](https://github.com/apache/magpie/blob/main/tools/apache-projects), and the
ASF-security forwarder shape in
[`tools/gmail/asf-relay.md`](../../tools/gmail/asf-relay.md).

## Organization identity

Brand / display metadata, surfaced by the website (and any skill that
shows which organization a project belongs to). `logo` is the asset the
site renders for projects under this organization.

```yaml
organization_identity:
  id: ASF                              # matches the organizations/<id>/ dir name
  name: "Apache Software Foundation"   # full name, longer than the id; shown on the website
  url: https://www.apache.org/
  logo: https://www.apache.org/foundation/press/kit/asf_logo.svg
```

## Governance vocabulary

How the ASF names the roles and rules the skills speak about abstractly.
These resolve the `<governance-body>` / `<project-stage>` placeholders and
the contributor-intake mechanism flag.

```yaml
governance_vocabulary:
  governance_body: "PMC"              # <governance-body> — Project Management Committee
  governance_body_full: "Project Management Committee"
  member_role: "PMC member"
  committer_role: "committer"
  contributor_intake: icla            # ICLA on file before first commit (vs dco / none)
  project_stage_vocab: [incubating, top-level]   # <project-stage> — podling vs TLP
  private_governance_list: "private@<project>.apache.org"
```

## CVE authority

```yaml
cve_authority:
  tool: vulnogram                     # adapter under tools/cve-tool/ → tools/cve-tool-vulnogram/
  allocate_url: https://cveprocess.apache.org/allocatecve
  record_url_template: https://cveprocess.apache.org/cve5/<CVE-ID>
  source_tab_url_template: https://cveprocess.apache.org/cve5/<CVE-ID>?tab=source
  email_preview_url_template: https://cveprocess.apache.org/cve5/<CVE-ID>?tab=email
  states: [allocated, review-ready, publish-ready, public]   # Vulnogram DRAFT/REVIEW/READY/PUBLIC
  publication_propagation: poll        # Vulnogram has no webhook
  emits_allocation_email: true         # Vulnogram auto-emails the assigner list
  reviewer_channel: mailing-list       # PMC reviews on the private list
  unused_ids: reuse                    # keep an unused CVE ID for the next issue (or: retract)
  # Resolves the <cve-tool-url> placeholder used in agnostic skills:
  cve_tool_url: https://cveprocess.apache.org
  vulnogram:
    # The ASF CNA's UUID: the assignerOrgId of every Apache CVE record, the
    # same for every project. Only the generated CVE JSON uses it; allocation
    # does not.
    asf_org_id: f0158376-9dc2-43b6-827c-5f631a4d8d09
    # Vulnogram posts a record title without the whole word `Apache` as
    # `<distinct affected products, first-seen order, joined with ", ">: <title>`,
    # and the 256-character schema limit applies to that. The record
    # generator reads this through the configuration chain, so every ASF
    # project gets the posted-length check without setting anything; a
    # project's own `[cna].title_product_prefix` in cve-json-config.toml wins.
    title_product_prefix: true
```

## Governance gate

```yaml
governance:
  cve_allocation_gate: pmc-member      # ASF PMC membership via OAuth into Vulnogram
  gate_label: "PMC"
  release_vote_gating: true            # ASF release process gates on outstanding security work
  roster_url: https://projects.apache.org/committee.html?<project>
```

## Security inbox

```yaml
security_inbox:
  kind: mailing-list
  foundation_security_address: security@apache.org   # ASF security team forwards reports here
  bcc_private_list: true                              # no project security list: reporter drafts Bcc private_list
  cve_tool_senders: [security@apache.org]             # organization-wide CVE bookkeeping sender
  has_forwarder_relay: true
  list_filter_query: "list:<security-list-domain>"
  reporter_response_timeout_days: 14   # ASF policy: a silent reporter must not block the team
```

## Forwarders

```yaml
forwarders:
  enabled: [asf-security]              # ASF security team relays reports onto project lists
  asf-security:
    contact_handle: security@apache.org
    # Same values as the ASF default in tools/forwarder-relay/README.md.
    sender_pattern: '^[^@\s]+@apache\.org$'
    list_sender_pattern: '\svia\s+(private|security)\s*<\1@(?:[a-z0-9-]+\.)+apache\.org>$'
    list_cc_pattern: 'security@apache\.org'
    list_message_id_pattern: '[^@\s<>]+@security\.apache\.org'
    preamble_match: '^\s*Dear\s+(?:[^,]{1,100}?\s+)?PMC,\s+(?:The\s+(?:following\s+)?)?security\s+vulnerability\s+report\s+has\s+been\s+received\s+by\s+the\s+Apache\s+Security\s+Team'
    credit_extraction_rule: "first-line-matching:^Reported by:\\s+(.+)$"
```

## Mail provider

```yaml
mail_provider:
  primary: gmail-mcp                   # triager Gmail account via tools/gmail/
  fallback: ponymail                   # read-only ASF archive backstop
```

## Archive system

```yaml
archive_system:
  kind: ponymail                       # lists.apache.org
  list_domain: <project>.apache.org
  search_url_template: "https://lists.apache.org/list?{list}:{year}-{month}:{query}"
  api_query_url_template: "https://lists.apache.org/api/thread.lua?list={list}&domain={list_domain}&id={thread_id}"
  advisory_thread_url_template: "https://lists.apache.org/thread/{thread_id}?{list}@{list_domain}"
  advisory_publication_signal_url: "https://lists.apache.org/list.html?<users-list>"
  # Resolves the <mail-archive-url> placeholder used in agnostic skills:
  mail_archive_url: https://lists.apache.org
```

## Inference endpoint

The Foundation-wide sanctioned-inference gateway, **LLMAO**
(`llm.apache.org`), live since September 2026. A committer authenticates
with a personal access token; spend is attributed per key. Projects
inherit this as the ASF-hosted option for the vendor-neutrality
requirement in
[RFC-AI-0004 § Principle 3](https://github.com/apache/magpie/blob/main/docs/rfcs/RFC-AI-0004.md); it does not
displace whatever agent harness a maintainer already runs.

```yaml
inference:
  gateway: https://llm.apache.org
  auth: pat                            # committer personal access token
  status: pilot                        # not GA — see privacy_class and limitations
  # Privacy classification for the approved-LLM gate. LLMAO is NOT
  # default-approved for foundation private data: it serves from rented
  # third-party GPU hardware and pilot traffic is visible to llmao admins.
  # See tools/privacy-llm/models.md — "Carve-outs from the *.apache.org rule".
  privacy_class: project-internal      # public + project-internal only
  recommended_model: gemma4-26b        # reasoning off by default — see note below
  models:
    - id: gemma4-26b
      context_tokens: 131072
      modalities: [text, vision]
      tools: true
      reasoning_on_by_default: false
    - id: qwen3.8-27b
      context_tokens: 131072
      modalities: [text, vision]
      tools: true
      reasoning_on_by_default: true
    - id: qwen3-8b
      context_tokens: 40960
      modalities: [text]
      tools: true
      reasoning_on_by_default: true
  known_limitations:
    # spend_usd reports 0.00 for self-hosted models — no cost map yet, so
    # budget-based routing decisions cannot be made from gateway data.
    - budgets_do_not_meter_self_hosted
    # No automatic restart: a host restart leaves the box up, model down.
    - no_automatic_model_restart
```

**Pick a model whose reasoning is off by default.** A reasoning model
emits nothing while it thinks; agent clients abandon the stream and
retry, so the box runs the same generation twice for a response nobody
reads. `gemma4-26b` is the default for that reason.

**Connecting an agent.** Claude Code talks to the gateway with
environment variables alone — LiteLLM exposes `/v1/messages`, so no shim
is needed:

```bash
export ANTHROPIC_BASE_URL=https://llm.apache.org
export ANTHROPIC_AUTH_TOKEN=<your PAT>
export ANTHROPIC_MODEL=gemma4-26b
```

Throughput is single-stream and memory-bandwidth bound, so the models sit
closer together than their parameter counts suggest (~128 tok/s for
`gemma4-26b`, ~46–54 tok/s for the others). The difference shows up under
concurrency, where `qwen3.8-27b` reaches 20+ simultaneous requests and
`gemma4-26b` reaches 4. All published figures come from synthetic load;
recorded real usage is still only a few hundred requests.

Verified 2026-12-14 with a committer PAT from Claude Code using
`gemma4-26b`: plain conversation and tool use (`Read`, `Bash`, `Skill`)
worked end to end, including an `issue-triage` pass over three open
`apache/magpie` issues ([issue 1260](https://github.com/apache/magpie/issues/1260)).
Claude Code's server-side Auto mode safety check is not passed through, so
actions fall back to manual approval prompts.

Source: Andrew Musselman, *"llmao progress Sep 14"*,
`discuss@rai.apache.org`, 2026-09-14.

## Project metadata

```yaml
project_metadata:
  kind: apache-projects-mcp            # comdev MCP wrapping projects.apache.org/json
  mandatory: true                      # for ASF projects the MCP is a pre-flight prerequisite
  install_source: "apache/comdev @ main (mcp/apache-projects-mcp)"
```

## Release process

```yaml
release_process:
  release_manager_lookup_cascade:
    - kind: roster_file
      path: "release-trains.md"
    - kind: wiki_url
      url: "https://cwiki.apache.org/confluence/display/<PROJECT>/Release+Managers"
    - kind: mailing_list_vote_thread
      list: "<dev-list>"
  artifact_registries: [pypi, artifacthub]
  # Resolves agnostic-skill placeholders:
  release_dist: https://dist.apache.org/repos/dist          # <release-dist>
  project_wiki: https://cwiki.apache.org/confluence/display/<PROJECT>   # <project-wiki>
  announce_list: announce@apache.org                         # <announce-list>
  # Automated (CI) release signing — ASF-specific option, offered by
  # `release-prepare automated-signing` only under this organization.
  # Policy: https://infra.apache.org/release-signing.html#automated-release-signing
  automated_signing:
    policy_url: https://infra.apache.org/release-signing.html#automated-release-signing
    key_request_channel: infra-jira            # https://issues.apache.org/jira/projects/INFRA
    key_request_background: INFRA-23996
    approval_body: security@apache.org        # Security Team approves the workflow before use
    key_spec: "4096-bit RSA, signing-only, private half held by infra-root only"
    trusted_publishing_action: apache/tooling-actions/upload-to-atr   # pin by commit SHA
    validation: "every signed artefact rebuilt bit-by-bit identical on trusted hardware before publication"
```

## Roster

```yaml
roster:
  source: roster-file:release-trains.md   # canonical security-team / RM source for ASF projects
```

## Tracker conventions

```yaml
tracker:
  visibility: private                  # ASF security tracker existence is itself confidential
  board: github-projects-v2
```

## Contributor activity

```yaml
contributor_activity:
  repository_areas:                    # contributor-metrics score --repo-area GLOB=AREA
    "*-site": website                  # an ASF project's <project>-site repository is its website
```
