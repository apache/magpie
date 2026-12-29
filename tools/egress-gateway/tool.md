<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Tool: egress-gateway](#tool-egress-gateway)
  - [What this tool provides](#what-this-tool-provides)
  - [Why this is its own tool](#why-this-is-its-own-tool)
  - [Relationship to RFC-AI-0003](#relationship-to-rfc-ai-0003)
  - [How adopters consume this tool](#how-adopters-consume-this-tool)
  - [What this tool is NOT for](#what-this-tool-is-not-for)
  - [Declared egress surfaces](#declared-egress-surfaces)
  - [Failure modes](#failure-modes)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/legal/release-policy.html -->

# Tool: egress-gateway

This directory documents the **egress-gateway** tool — a local
host-allowlisting HTTP(S) forward proxy that constrains *where* framework
tools may send data. It is the network-layer egress-control chokepoint that
backstops the LLM-routing controls in
[RFC-AI-0003](../../docs/rfcs/RFC-AI-0003.md).

How-to (run it, point tools at it, extend the allowlist) lives in
[`README.md`](README.md). This file is the **what** and **why**.

## What this tool provides

A `proxy.py`-based forward proxy bound to loopback. The only first-party
code is a `proxy.py` plugin (`egress_gateway.allowlist.EgressAllowlistPlugin`)
that enforces a **default-deny host allowlist** in the
`before_upstream_connection` hook: a CONNECT / request to any host not on the
allowlist is rejected with `403` before an upstream socket is opened.

The default allowlist covers general-purpose services such as GitHub,
Google APIs and PyPI, but **not** ASF-specific hosts such as
`issues.apache.org` or `*.apache.org`. Loopback is always allowed.
Adopters can extend it via `EGRESS_ALLOW_EXTRA`, but that override
applies to the entire gateway process, not a single project.

## Why this is its own tool

Egress control is cross-cutting — it is not specific to one fetch backend or
one skill, so it does not belong under `tools/gmail/` or inside any single
skill (which would create N drifting copies). It is also **not** LLM-specific:
it governs *all* tool egress (mail fetch, roster lookups, issue-tracker
writes), which is a different concern from the PII redactor and approved-LLM
gate that RFC-AI-0003's `tools/privacy-llm/` already owns. A dedicated tool
keeps the egress policy in one auditable place.

It depends on `proxy.py` (a third-party forward proxy), so it cannot live
inside the stdlib-only `tools/privacy-llm/` sub-tools without polluting their
dependency-free contract.

## Relationship to RFC-AI-0003

RFC-AI-0003 protects foundation-private data flowing *into LLMs* with two
mechanisms (PII redactor + approved-LLM gate). Both operate at the
application layer. They do not, by themselves, stop a skill — or a
prompt-injection payload riding in an inbound report — from exfiltrating
private data over an **arbitrary HTTP call** (the gap noted in
[`docs/setup/secure-agent-setup.md`](../../docs/setup/secure-agent-setup.md):
`Bash(curl *)` egress bypasses the sandbox proxy).

The egress-gateway narrows that gap at the network layer: a client that sends
its traffic through the gateway cannot reach a host outside the default-deny
allowlist, even if a higher layer is tricked into trying. Two limits bound
that claim:

- **It covers only clients that honour the proxy variables.** The gateway is
  reached through `HTTPS_PROXY` / `HTTP_PROXY`. A program that ignores them, a
  command that unsets or overrides them, or a non-HTTP protocol (raw TCP, DNS,
  SSH) does not pass through the gateway at all; stopping those is the
  sandbox's network layer and permission rules, not this tool.
- **The allowlist includes general-purpose write hosts.** The default set
  admits `github.com`, `api.github.com`, `*.githubusercontent.com` and
  `*.googleapis.com` (plus package hosts). Data can be
  written to those hosts (a gist, an issue, a file in a cloud document), so
  the gateway limits *which services* receive egress, not *what* is sent to
  them or *on whose account*.

It is **defence-in-depth**, layered under — not a replacement for — the
redactor and the gate. See RFC-AI-0003 §4.4.

## How adopters consume this tool

1. Run the gateway (outside the sandbox — it needs to bind a port and make
   unrestricted outbound; that is the point). See [`README.md`](README.md).
2. Point tool egress at it with `HTTPS_PROXY`/`HTTP_PROXY`, persisted
   per-machine in `.claude/settings.local.json`'s `env` block.
3. Allow loopback in `sandbox.network.allowedDomains` so sandboxed tools can
   reach it (loopback-only; does not widen the internet egress surface).

The gateway and sandbox enforce separate allowlists, and the project-local ASF sandbox fragment does not extend the gateway.
The allowlist belongs to the gateway process, so the scope of a grant is the set of projects pointed at that process.
A project with `organization: ASF` runs its own gateway on its own port, with the ASF hosts in `EGRESS_ALLOW_EXTRA`, and only that project's proxy variables point at it: see [ASF projects](README.md#asf-projects).
Do not add ASF hosts to a gateway other projects use: that grants them to every project on it.

## What this tool is NOT for

- **Not** an LLM router or a replacement for `tools/privacy-llm/`. It does not
  redact content and does not gate which LLM may receive data — it gates which
  *host* any tool may reach.
- **Not** a payload/content firewall. It tunnels HTTPS via `CONNECT` and
  allow/denies by host only — no TLS interception, no URL-path or body
  inspection.
- **Not** a sandbox replacement. The sandbox still owns filesystem isolation,
  credential denial, and bind restrictions; the gateway only adds an
  egress-allowlist chokepoint for outbound HTTP(S).

## Declared egress surfaces

**The default is zero outbound calls.**  The framework guarantees that no tool
makes a network call unless the skill it backs explicitly performs an adapter
action (PRINCIPLE 10).  This guarantee rests on two pillars:

1. **Only declared adapter tools may egress.**  Tools that declare a
   `contract:*` capability in their `README.md` are the named egress surfaces —
   they communicate with their designated external systems (tracker APIs, mail
   services, VCS hosts, CVE authorities, etc.) on behalf of skill steps that
   ask for it.  The `egress-gateway` proxy itself is also a declared surface;
   all other `substrate:*` tools are network-free by design.

2. **The validator enforces the invariant.**  `tools/skill-and-tool-validator/`
   check #21 (`no-telemetry-import`) scans every Python file owned by a
   `substrate:*` tool — under `src/` and at the tool root alike, excluding
   `tests/` — for network-calling imports (`requests`, `httpx`, `aiohttp`,
   `urllib.request`, `http.client`, `socket`, in both `import x` and
   `from x import` form) and flags any hit as a SOFT advisory.  A substrate
   tool that accidentally grows a network import is surfaced in the
   validator's output before it is merged.

   Two limits worth stating plainly.  The check is **advisory unless
   `--strict`**, so an accidental import can merge on a run that does not
   pass the flag — it is a tripwire the reviewer reads, not a gate that
   stops the merge.  And the library list is deliberately non-exhaustive:
   it catches the common accidents, not a determined author.

The declared egress surfaces as of this writing:

| Tool | Capability | Egresses to |
|------|-----------|-------------|
| `egress-gateway` | `substrate:sandbox` | any host on the allowlist (forward proxy) |
| `bitbucket` | `contract:change-request` | Bitbucket Cloud / Server REST API |
| `fossil` | `contract:tracker + contract:source-control` | Fossil repository host |
| `github`, `github-body-field`, `github-rollup`, `ghsa` | `contract:tracker` / `contract:source-control` / `contract:security-cross-ref` | GitHub API (`gh` CLI) |
| `gmail` | `contract:mail-source + contract:mail-create + contract:mail-archive` | Gmail API |
| `jira`, `jira-patch` | `contract:tracker` / `contract:change-request` | Jira REST API |
| `maildir`, `mail-source`, `mail-archive`, `mail-patch` | `contract:mail-*` | local maildir / IMAP |
| `osv` | `contract:security-cross-ref` | OSV.dev REST API |
| `asf-nexus` | `contract:release-staging` | `repository.apache.org` staging repository (read-only `GET`s) |
| `ponymail` | `contract:mail-archive + contract:mail-source` | PonyMail REST API |
| `sourcehut` | `contract:tracker + contract:source-control + contract:mail-archive` | sourcehut API |
| `vcs` | `contract:source-control` | generic VCS host |
| `apache-projects`, `asf-svn`, `cve-org`, `cve-tool`, `cve-tool-vulnogram`, `forwarder-relay`, `scan-format` | `contract:*` | ASF / CVE authorities / relay |

All remaining tools (`substrate:*`) make no outbound calls.

## Failure modes

| Symptom | Likely cause | Remediation |
|---|---|---|
| Gateway exits with `Operation not permitted` on bind | Started inside the sandbox | Run it from a non-sandboxed context — binding a listener is blocked under the sandbox |
| Gateway exits with `PermissionError: '.../.proxy'` | `$HOME` not writable for the process | `HOME=/tmp/egress-home … egress-gateway` |
| Sandboxed tool gets `Operation not permitted` reaching `127.0.0.1:PORT` | Loopback not in `sandbox.network.allowedDomains` | Add `localhost` + `127.0.0.1` (see `docs/setup/sandbox-troubleshooting.md`) |
| A legitimate host returns `403 CONNECT rejected` | Host not on the allowlist | Add it via `EGRESS_ALLOW_EXTRA`, or extend `ALLOW_EXACT`/`ALLOW_SUFFIXES` and keep it in sync with `sandbox.network.allowedDomains` |
