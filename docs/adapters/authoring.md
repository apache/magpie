<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Authoring an adapter](#authoring-an-adapter)
  - [Three homes for an adapter](#three-homes-for-an-adapter)
  - [Authoring a tool adapter](#authoring-a-tool-adapter)
    - [Choosing an implementation](#choosing-an-implementation)
  - [Authoring an organization](#authoring-an-organization)
  - [After authoring](#after-authoring)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Authoring an adapter

When Magpie ships no [adapter](../vendor-neutrality.md#tool-adapters) for
your backend — a forge, a CNA tool, a chat system, a mail archive, a VCS,
or a whole [organization](../../organizations/README.md) profile — you
author one. The skills stay agnostic: they target a *capability*, and
your adapter supplies the concrete backend. This guide is the how-to; the
[registry](registry.md) is the index of what already exists.

## Three homes for an adapter

| | In-tree (upstream) | In your adopter repo | External (another repo) |
|---|---|---|---|
| **Where it lives** | a PR into `apache/magpie` | `<project-config>/.apache-magpie-overrides/` | a repo you/the community maintain |
| **License** | Apache-2.0 ([§18](../../PRINCIPLES.md#18-contributions-land-under-apache-license-20)) | yours | the author's |
| **Who reuses it** | every adopter on that backend | your project | anyone who wires it in |
| **Discovery** | shipped in-tree | committed in your repo | optionally listed in the [registry](registry.md) |
| **Install** | ships with the framework | committed override | you wire it in deliberately — never auto-fetched ([§14](../../PRINCIPLES.md#14-one-easy-install-that-upgrades-and-reconciles-never-vendored-copies)) |

All three are first-class. Contribute upstream when the backend is one
other projects share; keep it in your adopter repo when it is specific to
your project; keep it external when a third party maintains it or it is
shared across your repos but not in Magpie. See
[`docs/extending.md`](../extending.md) for the same model applied to every
extension type.

## Authoring a tool adapter

A tool adapter fulfils a capability *contract* for one backend.

1. **Find the contract.** Pick the `tools/<contract>/` whose capability
   you are implementing (e.g. [`tools/cve-tool/`](../../tools/cve-tool/)
   for a CNA tool, [`tools/mail-archive/`](../../tools/mail-archive/) for
   an archive). Its README enumerates the methods/verbs your adapter must
   provide. If no contract exists for the capability, propose one first.
2. **Choose an implementation** for the required operations using the
   [criteria below](#choosing-an-implementation).
3. **Create the adapter directory** — `tools/<contract>-<backend>/` (in
   tree) or a directory in your own repo (external). Implement the
   contract's operations.
4. **Declare the metadata** the validator requires (see
   [`tools/AGENTS.md`](../../tools/AGENTS.md)):
   - a `**Capability:** contract:NAME` (or `substrate:NAME`) line in the README;
   - a `## Prerequisites` section (runtime, CLIs, credentials, network);
   - optionally an `**Organization:** <org>` line if the adapter belongs
     to a specific organization.
5. **Wire it in.** Point your `<project-config>/project.md` *Tools
   enabled* manifest (or the relevant capability key, e.g.
   `cve_authority.tool`) at the adapter. Skill bodies never change.
6. **Add an eval** ([§9](../../PRINCIPLES.md#9-eval-is-a-release-blocking-discipline))
   under `tools/skill-evals/evals/` so the adapter's behaviour is graded,
   not just demoed.

The [`write-skill`](../../plugins/magpie-utilities/skills/write-skill/SKILL.md) flow and
[`CONTRIBUTING.md`](../../CONTRIBUTING.md) walk the conventions in detail;
`skill-and-tool-validate` enforces the capability + prerequisites lines.

### Choosing an implementation

For an HTTP API, default to a small client built on Python's standard library, as the [`vetted-ops` HTTP operations](../../tools/vetted-ops/README.md#prerequisites) do with `urllib.request`.
This avoids adding a CLI or SDK to install and pin.
Use an existing CLI only when it has an approved execution path using host credentials outside the sandbox, as [`gh`](../../tools/github/README.md#prerequisites) does, or provides substantial functionality beyond basic HTTP requests that a client would otherwise need to reimplement, as `git` does.
The shipped Claude Code [secure setup](../setup/secure-agent-setup.md#the-frameworks-own-claudesettingsjson) denies `curl` commands and limits in-sandbox network access to allowlisted hosts.

For either choice, read the [vetted-operation execution routes](harnesses/vetted-operations.md) and [their guarantees and limits](../../tools/vetted-ops/README.md#what-it-actually-guarantees) before implementing.
`vetted-ops` limits calls to defined operations and validates their inputs.
The dispatcher enforces `--caller` grants and checks the policy against the checkout's approved copy before writes.
The read and write entry points are separate; caller names are not a security boundary.
The agent harness handles required user confirmation.

Check:

- The required operations, inputs and outputs, and read or write scope.
- Where the adapter runs, whether its dependencies are available, and whether commands and network destinations are permitted.
- How credentials are supplied and scoped, and how the execution path restricts operations and protects credentials.

Test the required operations in the supported agent environment, including success and failure handling.
Use recorded fixtures for offline CI tests; run live checks separately in the supported agent environment.

In the adapter's README, below `## Prerequisites`, record the choice, its main trade-offs, and any setup or integration that still needs verification.
Revisit the choice when required operations or execution routes change.

## Authoring an organization

An organization groups governance vocabulary + capability→adapter
selections + identity for every project under one governing body. To add
one, copy [`organizations/_template/`](../../organizations/_template/) to
`organizations/<org>/`, fill in `organization.md` (identity incl. `logo`,
governance vocabulary, and the backend bundle), and point projects at it
with `organization: <org>`. See
[`organizations/README.md`](../../organizations/README.md).

## After authoring

- **Contributing upstream?** Open the PR; once it merges and adopters run
  `/magpie-setup update`, the adapter is available to everyone.
- **Keeping it external?** Optionally add a row to the
  [registry](registry.md#community--external-adapters) so others can
  discover it — discovery only, no install.
