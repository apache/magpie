<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [`tools/security-model-built-in/`](#toolssecurity-model-built-in)
  - [Prerequisites](#prerequisites)
  - [Operations](#operations)
  - [Interface mapping](#interface-mapping)
  - [Configuration](#configuration)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# `tools/security-model-built-in/`

**Capability:** contract:security-model

**Kind:** implementation

**Vendor:** agnostic

The default implementation of the [`tools/security-model/`](../security-model/) contract, selected by `security_model.implementation: built-in`.
It installs nothing:
the Magpie security skills perform every action themselves, following the published rubric the project names in `security_model.rubric`, read by URL and never copied into the framework.
It is also what every other implementation falls back to for an action it does not provide.

## Prerequisites

- **Runtime:** None — the security skills are the runtime.
- **CLIs:** None beyond those the security skills already use.
- **Credentials / auth:** None.
- **Network:** read access to the rubric URL in `security_model.rubric`.

## Operations

| Action | Performed by |
|---|---|
| `prepare` | [`security-model-prepare`](../../plugins/magpie-security/skills/model-prepare/SKILL.md), writing the draft to the rubric's section structure |
| `backtest` | `security-model-prepare` (before sign-off) and [`security-model-update`](../../plugins/magpie-security/skills/model-update/SKILL.md) (the regression check) |
| `verify` | [`security-model-verify`](../../plugins/magpie-security/skills/model-verify/SKILL.md) |
| `update` | `security-model-update` |
| `route` | [`security-issue-triage`](../../plugins/magpie-security/skills/issue-triage/SKILL.md), applying the model's disposition precedence |
| `export` | [`security-submit-to-oss-scan`](../../plugins/magpie-security/skills/submit-to-oss-scan/SKILL.md), writing the summary a scanner takes |

## Interface mapping

With the default rubric, the [Alpha-Omega threat-model specification](https://github.com/alpha-omega-security/threat-model), the interface items sit in these sections, which are the section numbers the security skills cite:

| Contract item | Section |
|---|---|
| Header and rubric pin | §1.1 |
| Inputs and trust | §1.7 (per-input trust table) |
| Provided properties | §1.11 |
| Disclaimed properties | §1.12 |
| Known non-findings | §1.15 |
| Closed disposition set and precedence | §1.17 |
| Open questions | §1.18 |

A project that names another rubric maps its sections here in its own `<project-config>/security-model.md`.

The rubric pin reads `<rubric name> <version> @ <commit>`, the published release and commit the run followed, for example `Alpha-Omega threat-model 1.2.1 @ 192fd60`.

## Configuration

```yaml
security_model:
  implementation: built-in
  rubric: https://github.com/alpha-omega-security/threat-model
```
