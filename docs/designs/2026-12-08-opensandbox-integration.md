<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [OpenSandbox as the whole-agent boundary for 1.0](#opensandbox-as-the-whole-agent-boundary-for-10)
  - [Problem](#problem)
  - [What OpenSandbox provides](#what-opensandbox-provides)
  - [Proposed integration](#proposed-integration)
  - [Phased plan](#phased-plan)
  - [Open questions](#open-questions)
  - [Alternatives](#alternatives)
  - [Risks](#risks)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# OpenSandbox as the whole-agent boundary for 1.0

**Status:** Proposed. Phase 1 launch-shape documentation is in [`docs/adapters/harnesses/opensandbox.md`](../adapters/harnesses/opensandbox.md); phases 2 to 4 are not built. Tracks [apache/magpie#2551](https://github.com/apache/magpie/issues/2551).
**Family:** `setup`, `security`.
**Capability:** `substrate:sandbox`, `capability:platform`.

## Problem

The sandboxes the agents ship with enclose shell commands and their children.
They do not enclose the agent process: in Claude Code the file tools, hooks and local MCP servers run outside the sandbox.
Published escapes have gone through that gap, where a file the agent writes inside the sandbox is executed later by a component outside it.

Magpie's clean environment, action guard, permission rules and vetted operations narrow what the agent can do, but they do not add the missing process boundary.
A supported whole-agent sandbox closes it, and is the advisable setup for unattended runs, runs with approval prompts disabled, and agents for which Magpie configures no OS sandbox.

## What OpenSandbox provides

The facts below are from the upstream documentation checked on 2026-11-30 for OpenSandbox 1.3.0.

- **Runtime:** runc by default; gVisor, Kata (QEMU) or Kata with Firecracker as a server-wide setting, not per sandbox.
  A separate Fast Sandbox backend runs Firecracker microVMs on Kubernetes.
- **Egress:** a sidecar in the sandbox's network namespace with domain, wildcard, IP and CIDR rules, DNS filtering, packet-level default-deny and a fail-closed start.
  Port rules are TCP only, UDP and QUIC rely on DNS lease timing, and the network policy is not usable under gVisor, so Kata is the secure runtime that works with egress control.
- **Credentials:** a Credential Vault gives the sandbox placeholder values and injects real headers into allowed HTTPS requests.
  It requires `dns+nft` and a default-deny policy, and bound hosts are HTTP/1.1 only.
  On Kubernetes, pausing deletes the pod, so a resumed sandbox starts with an empty vault.
- **Coding agents:** upstream has examples for Claude Code, Gemini CLI and Codex CLI.
  The Claude Code example passes the real token as `ANTHROPIC_AUTH_TOKEN` instead of using the vault.

## Proposed integration

Treat OpenSandbox as an **outer boundary around the whole agent**, not as a replacement for Magpie's layers.
Magpie keeps the clean environment, the action guard, the permission rules and vetted operations; OpenSandbox supplies the process, filesystem and network boundary those layers cannot.

1. **A harness adapter page**, `docs/adapters/harnesses/opensandbox.md`, beside the existing harness pages.
   It documents the launch shape: the agent starts inside an OpenSandbox sandbox, with the repository mounted at the project root, the clean environment applied by Magpie, and the sandbox runtime set to Kata whenever egress control or the Credential Vault is used.
2. **A setup profile** in `tools/agent-isolation/` that builds the sandbox request from the project configuration.
   It would not start OpenSandbox itself; it would produce the request and the commands, so the operator keeps control of the server and credentials.
3. **The Credential Vault for model and forge credentials.** Model tokens go through the vault, not the agent environment, on every runtime that needs one.
   The Claude Code example's `ANTHROPIC_AUTH_TOKEN` shape is not adopted.
4. **Vetted operations stay host-side.** They need GitHub credentials outside the agent's sandbox, so they keep running through the existing dispatcher on the operator's machine.
   The design question is how the agent reaches that dispatcher from inside the whole-agent sandbox without widening the sandbox; the likely answer is the existing local gateway pattern, with a project-scoped socket.
5. **`sandbox-lint` learns the OpenSandbox policy.** It checks the runtime choice, the egress default-deny, the Credential Vault requirement, the repository mount and the absence of host mounts beyond the project.
6. **Setup skills route to the adapter.** `isolated-setup-install`, `-verify`, `-doctor` and `-update` gain an OpenSandbox branch that follows the adapter page, much as the Grok and Antigravity branches do today.

The agent's own built-in sandbox should be left as the inner layer where it still starts inside the whole-agent sandbox, and turned off only where the two cannot compose.
That choice is per harness and belongs in the adapter page, not in a global default.

## Phased plan

1. **Documentation and setup shape.** The adapter page, the approaches page update, and the launcher commands. No new runtime dependency.
2. **Credential Vault and vetted-operation reachability.** The model-token mapping and the local route to the host-side dispatcher.
3. **`sandbox-lint` checks and setup-skill routing.** A failing check for a request that drops the whole-agent boundary.
4. **A behavioural eval** for one sandboxed run and one known denial, following the pattern of the other harness adapters.

## Open questions

- How do vetted operations map onto the vault, given that they need GitHub credentials outside the agent's sandbox?
- Can the agents' built-in sandboxes still start inside the OpenSandbox runtime, or should some be turned off with the whole-agent boundary documented instead?
- How does `sandbox-lint` verify a policy it cannot read directly from the agent's settings?
- Which runtime is the default recommendation: Kata for egress control, or plain containers for the simplest local setup?
- What is the minimum supported OpenSandbox version, and how does the setup check it?

## Alternatives

- **Replace the agents' built-in sandboxes for interactive workstation use.** Rejected: the whole-agent boundary is for unattended and high-risk runs; interactive users keep the native sandbox and the existing setup.
- **A hosted or managed sandbox service.** Rejected: OpenSandbox is chosen because it is self-hosted, Apache-2.0 and has no vendor account.
- **Change the action guard's rules for this runtime.** Rejected: the guard is harness-neutral and must stay byte-for-byte the same.
- **Vendor an OpenSandbox client into the framework.** Rejected unless the setup genuinely needs it; the first phase produces commands and a request, not a new runtime dependency.

## Risks

- The vault's Kubernetes behaviour after a pause can lose credentials; the setup must fail visibly rather than run with empty ones.
- gVisor and the network policy are mutually exclusive upstream; a request that picks both must be refused, not silently downgraded.
- A whole-agent sandbox that cannot reach the host-side vetted operations would push users back to widening the sandbox, which defeats the boundary.
- The upstream agent examples are not security-reviewed; Magpie should not copy their credential handling.
