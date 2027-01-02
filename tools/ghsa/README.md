<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [`tools/ghsa/`](#toolsghsa)
  - [Prerequisites](#prerequisites)
  - [Configuration](#configuration)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# `tools/ghsa/`

**Capability:** contract:security-cross-ref

**Kind:** implementation

**Vendor:** GitHub

GitHub Advisory Database client for published vulnerability records, GHSA and CVE aliases, and affected package versions.
Package reads require a final `advisory_type` argument.
Check a package with separate `reviewed` and `malware` requests.
See [`tool.md`](tool.md) for lookup recipes, coverage, and confidentiality rules.

## Prerequisites

- **Runtime:** Python 3.14+ via `uv` through the [vetted-ops dispatcher](../vetted-ops/).
- **CLIs:** `gh`, `vetted-op-read` (from vetted-ops), and `jq` for the examples.
- **Credentials / auth:** The user's GitHub.com login in `gh`.
- **Network:** `api.github.com` via `gh api`.

## Configuration

Select this backend with `security_cross_ref.tool: ghsa` in `<project-config>/project.md`.
Set the default ecosystem with `security_cross_ref.ecosystem`.
See the [project template](../../plugins/magpie-setup/templates/project.md#security-cross-reference) and the [supported ecosystems](tool.md#per-project-configuration).
