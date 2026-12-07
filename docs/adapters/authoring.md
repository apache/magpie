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

Use the steps below to choose an implementation for the operations your adapter needs to support.
Compare an existing CLI, SDK, or MCP integration with a custom client, and record the decision in the adapter's README.

#### Before you start

Before comparing options, read the [vetted-operation execution routes](harnesses/vetted-operations.md) and [their guarantees and limits](../../tools/vetted-ops/README.md#what-it-actually-guarantees).
`vetted-ops` limits calls to defined operations and validates their inputs.
The dispatcher enforces `--caller` grants and checks the policy against the checkout's approved copy before writes.
The entry points separate read and write paths; caller names are not a security boundary.
The agent harness, such as Codex or Claude Code, handles the required user confirmation.
These requirements apply whether the adapter uses an existing tool or its own client.

#### 1. Define the required features and scope

List the required operations and their expected inputs and outputs.
Define their scope, such as the resource types and read or write actions the adapter must support.
Use the same scope to compare each implementation option.

For each operation, identify what it reads, changes, executes, or sends locally and remotely.
Consider whether the data is sensitive and whether an unwanted change can be undone.

**Example: Git operations.**
`git log` can read commit history already available locally.
Fetching from a remote server with `git fetch` reads data over the network and updates local objects and references.

#### 2. Identify authentication and access requirements

Identify how each operation authenticates, how credentials are supplied, and which permissions it needs.
Define the permitted resources and actions and any required user approval.
Check how the implementation, sandbox, and vetted operations enforce these limits and protect credentials.

**Example: reading private issues.**
If credentials used to read issues also permit updates, that permission does not by itself authorize the agent to make those updates.
Check whether credential permissions can be reduced to what is needed and whether the execution path can restrict the agent to permitted operations through controls such as `vetted-ops`.

For example, the shipped Claude Code [secure setup](../setup/secure-agent-setup.md#the-frameworks-own-claudesettingsjson) denies `curl` commands and limits in-sandbox network access to allowlisted hosts.
It runs `gh` and the vetted-operation dispatchers outside the sandbox so they can use host authentication.

#### 3. Compare costs: existing tools and libraries versus custom implementation

Among options that meet the functional and access requirements, compare the total work needed to implement, test, operate, and maintain the adapter.

- **Custom client.** For a small set of operations, it can avoid an additional CLI or SDK dependency and give direct control over requests and outputs.
  Account for the pagination, error handling, and API compatibility you would need to implement, test, and maintain.
- **Existing tool, library, or integration.** Check which required features it already provides and the implementation and testing work this saves.
  Consider whether you need capabilities that a custom client cannot readily provide.
  Include the work to integrate it, test the adapter, and maintain compatibility with dependency updates.

For either option, include the ongoing work to manage dependencies and troubleshoot failures in the supported environment.
As required features grow in scope or complexity, reassess how much code and test coverage each option leaves Magpie responsible for.

#### 4. Verify installation and execution in the supported environment

List the required runtimes, executables, and packages, including supported platforms and versions.
Confirm where the operation runs and that its dependencies are available in that environment.
Test the required operations there, including how the adapter handles successful results and failures.
State what unit tests or mocks cover and what has been tested in the supported agent environment.
Use recorded fixtures for offline CI tests; run live checks separately in the supported agent environment.

#### Record the decision

Base the choice on the required features, access requirements, and total implementation and ongoing costs.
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
