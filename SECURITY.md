<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Security policy](#security-policy)
  - [Reporting a vulnerability](#reporting-a-vulnerability)
  - [Supported versions](#supported-versions)
  - [Threat model](#threat-model)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Security policy

## Reporting a vulnerability

`apache/magpie` follows the [project security process](https://www.apache.org/security/).
Please report suspected vulnerabilities privately to `security@apache.org`.
The maintainers answer every report within 14 days.
Do not open public issues or pull requests for security reports.

## Supported versions

Only the latest patch release of each supported line receives security
fixes. Fixes land on `main` first, are cherry-picked onto the line's
`vX-Y-test` branch, and are released from `vX-Y-stable` (see
[`release-trains.md`](.apache-magpie-overrides/release-trains.md#release-branches-currently-in-flight)).

| Line | Branches | Supported | Notes |
|---|---|---|---|
| `0.9.x` | `v0-9-test` / `v0-9-stable` | Yes | Active supported line (latest `0.9.x` release only) |
| `< 0.9.0` (`0.1.0`) | — | No | Superseded by `0.9.x` |
| `main` | `main` | Development | Unreleased `.dev` builds; fixes land here before backport |

## Threat model

What the project treats as in scope and out of scope, the security
properties it provides and disclaims, the adversary model, and how
findings are triaged are documented in [docs/security/threat-model.md](./docs/security/threat-model.md).
