<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Agent isolation: where Magpie fits](#agent-isolation-where-magpie-fits)
  - [Where to read what](#where-to-read-what)
  - [Why agents are isolated](#why-agents-are-isolated)
  - [Families of isolation mechanisms](#families-of-isolation-mechanisms)
  - [What Magpie adds](#what-magpie-adds)
  - [Coverage per agent](#coverage-per-agent)
  - [Limits](#limits)
  - [Combining Magpie with a whole-agent sandbox](#combining-magpie-with-a-whole-agent-sandbox)
  - [See also](#see-also)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Agent isolation: where Magpie fits

Magpie is not a sandbox.
It configures the sandbox that each agent ships with, adds layers where that sandbox leaves gaps, and checks the configuration.
This page is the overview: where that setup sits among the ways to isolate a coding agent, what it does not cover, and how to add a sandbox around the whole agent.

## Where to read what

| You want to | Read |
|---|---|
| See the idea in one picture | The [Security and isolation](https://magpie.apache.org/#agent-isolation) section of the project site |
| Understand each layer and what it does not stop | [Security for your setup](../education/security-for-your-setup.md), with exercises in [lesson 12](../education/training/lesson-12-security-for-your-setup.md) |
| Install, verify and choose a mode | The [quick-start security page](../quick-start/security.md), then the full [secure setup guide](secure-agent-setup.md) |
| Know how each layer works and its residual risks | [`secure-agent-internals.md`](secure-agent-internals.md) |
| Know what the project claims and disclaims | The [threat model](../security/threat-model.md) |
| Compare the setup with other isolation approaches | This page |

## Why agents are isolated

A coding agent runs tools with the rights of the user who starts it, and it reads text written by strangers: issues, pull requests, dependencies, web pages, tool output.
An agent with access to private data, exposure to untrusted content, and a way to communicate externally meets all three conditions of what Willison calls the [lethal trifecta](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/).
Instructions and approval prompts do not remove that risk: studies report agents proposing an attacker's allow rule ([Yang et al.](https://doi.org/10.48550/arXiv.2610.22987)) and permission replies that delete a deny rule for secrets ([Fei et al.](https://arxiv.org/abs/2611.32195)).
A boundary enforced outside the model is the control that does not depend on the model's behaviour.
Network isolation is the best-measured one: in one harness benchmark it cut the attack success rate from 57.1% to 0.8%, at a utility loss of 24.5 percentage points ([Zhu et al.](https://doi.org/10.48550/arXiv.2610.07639), preprint, two tasks, one model).

## Families of isolation mechanisms

The families differ in how much kernel or hypervisor code lies between the agent and the host, and in which parts of the agent they enclose.

| Family | Boundary | What it typically encloses | Examples |
|---|---|---|---|
| Process sandbox in the host kernel | Shared host kernel, restricted by Seatbelt (macOS), bubblewrap and seccomp, or Landlock and seccomp (Linux) | Built into an agent: shell commands and their children only. Wrapped around an agent: the whole process | The sandboxes built into Claude Code, Codex CLI and Gemini CLI; Anthropic's sandbox runtime (srt); nono |
| Container | Shared host kernel; the runtime sets up mounts with host privileges | The whole agent | Dev Containers, plain Docker or Podman |
| User-space kernel | A kernel in user space between agent and host kernel | The whole agent | gVisor |
| MicroVM or VM | Own guest kernel on a hypervisor | The whole agent | Docker Sandboxes (`sbx`), Kata Containers, Firecracker, a dedicated VM |
| Self-hosted sandbox platform | One of the runtimes above, chosen by the operator, plus network and credential control around it | The whole agent | [OpenSandbox](https://github.com/opensandbox-group/OpenSandbox) |

Three properties of the process-sandbox family matter for how Magpie is used:

- **Seatbelt** is loaded through `sandbox-exec`, which its manual page marks as deprecated, with a profile language that Apple does not document.
- **Landlock** is a current Linux security module that lets any process restrict itself and its children irrevocably ([kernel documentation](https://docs.kernel.org/userspace-api/landlock.html)).
  It filters TCP ports, not host names, so a domain allowlist still needs a proxy.
  Codex CLI no longer uses it by default: on Linux it moved to bubblewrap and seccomp and keeps Landlock only as a legacy option ([Codex linux-sandbox README](https://github.com/openai/codex/blob/main/codex-rs/linux-sandbox/README.md)).
- **Built-in sandboxes enclose shell commands, not the agent.**
  In Claude Code, the file tools, hooks and local MCP servers run outside the sandbox ([Claude Code sandboxing](https://code.claude.com/docs/en/sandboxing)).
  Published escapes from built-in sandboxes have mostly gone through exactly that gap: a file the agent writes inside the sandbox, such as a Git hook, `core.fsmonitor` or an agent setting, is executed later by a component outside it.

## What Magpie adds

The [layers of the secure setup](../education/security-for-your-setup.md#the-layers-and-what-each-one-stops) are explained there with what each one does not stop.
This table only adds where each one lives, and the three supporting tools the education page does not cover.

| Layer | Where it lives |
|---|---|
| Clean environment: the agent starts with an empty environment and a fixed passthrough list, so inherited tokens do not reach the agent process itself unless named in `AGENT_ISO_ALLOW` | [`tools/agent-isolation/`](../../tools/agent-isolation/README.md) |
| Sandbox: for Claude Code, reads of `~/` denied except a short list, writes limited to the project and `~/.cache`, a short network allowlist, credential variables denied to sandboxed commands; for Codex CLI, `workspace-write` without network | [`.claude/settings.json`](../../.claude/settings.json), [`.codex/config.toml`](../../.codex/config.toml) |
| Action guard: a hook that parses each shell command and refuses known bad `gh`, `git` and `lefthook` shapes, and `uv` / `uvx` launches of the vetted-operation dispatchers that are spelled, chained or sourced other than the sandbox exclusions expect | [`tools/agent-guard/`](../../tools/agent-guard/README.md) |
| Permission rules and your approval | The same settings files, and the [secure setup guide](secure-agent-setup.md) |
| Vetted operations: a closed catalogue of GitHub and Git operations that runs outside the sandbox, so the token stays out of it | [`secure-agent-setup.md`](secure-agent-setup.md) |
| Container gateway: a policy proxy in front of the Docker or Podman API, so a container the agent starts cannot be privileged, join host namespaces or mount outside the project | [`tools/container-gateway/`](../../tools/container-gateway/README.md) |
| Egress gateway: an optional proxy that allows only listed hosts; not started automatically | [`tools/egress-gateway/`](../../tools/egress-gateway/README.md) |
| Sandbox lint: compares each agent's configuration with the expected baseline and fails on drift, also in CI | [`tools/sandbox-lint/`](../../tools/sandbox-lint/README.md) |

Compared with the built-in sandboxes alone, this gives three things they do not:
restrictive read defaults committed to the repository and checked for drift,
an environment without credentials before the agent starts (removing them only from child processes is not enough: [Isbarov et al.](https://arxiv.org/abs/2606.09935) report an API key read from the parent through `/proc/$PPID/environ`),
and deterministic rules for actions that leave the machine, such as pushes and comments.

The setup is designed against accidental credential leakage, opportunistic prompt injection, and credentials inherited through the environment ([threat model of the setup](secure-agent-internals.md#threat-model)).
The project threat model states the [trust boundaries](../security/threat-model.md#14-trust-boundaries), the [adversary model](../security/threat-model.md#110-adversary-model), and the [claimed](../security/threat-model.md#111-claimed-properties) and [disclaimed](../security/threat-model.md#112-disclaimed-properties) properties.

## Coverage per agent

| Agent | OS sandbox configured by Magpie | Action guard | Adapter status |
|---|---|---|---|
| Claude Code | Yes: srt with Seatbelt or bubblewrap | Yes | Reference setup |
| Codex CLI | Yes: Codex sandbox, network off | Yes | Experimental |
| Antigravity | Yes: terminal sandbox, user scope | Yes | Experimental, validated on macOS only |
| Pi | Yes: srt for shell commands | Yes | Experimental, validated on macOS only |
| Goose | Yes: srt for the whole process | Yes | Experimental, validated on macOS only |
| OpenCode, Kiro | No: the launcher strips the environment only ([#2546](https://github.com/apache/magpie/issues/2546)) | Yes | See the adapter pages |
| Grok | Yes: Grok sandbox with credential deny list, user scope | Yes | Experimental, validated on macOS only |
| Junie, GitHub Copilot | No (Junie has its own sandbox, not managed by Magpie) | Yes | Copilot: guide only |
| Cursor, Aider, local models | No: the launcher strips the environment only | No | Aider: guide only |

Sources: the [adapter registry](../adapters/registry.md) and the adapter page for each agent.

## Limits

- **No boundary of its own.** Magpie's protection cannot exceed the agent's sandbox, and that sandbox's vulnerabilities apply to a Magpie setup.
  For Claude Code, the file tools, hooks and local MCP servers are governed by permission rules only.
- **Uneven coverage.** Several supported agents get no OS sandbox from Magpie (see the table above).
- **Residual exfiltration paths.** The allowlist includes broad domains such as `github.com`, and the proxy filters by host name without inspecting content, so domain fronting remains possible.
  `excludedCommands` and the macOS option `enableWeakerNetworkIsolation` in the local template are not filtered.
- **Passthrough variables.** The launcher passes `SSH_AUTH_SOCK` through by design, so that Git over SSH works, and passes any variable named in `AGENT_ISO_ALLOW` (for example `AGENT_ISO_ALLOW=GH_TOKEN claude-iso`), which puts that token in the agent's environment.
- **The action guard is a policy check, not containment.** It covers the command shapes in the layer table above: Git and GitHub commands, and the `uv` / `uvx` launches of the vetted-operation dispatchers.
  It cannot see a script written to a file and run later.
  An internal error in the engine fails open.
  A missing launcher blocks the command, and so does a crash of the hook where the adapter is wired to fail closed, such as Goose (`on_failure: block`); see [agent-guard](../../tools/agent-guard/README.md).
  Its decisions are returned to the agent but not logged.
- **Local overrides.** A user can weaken the configuration on their own machine.
- **Platforms.** The sandbox configurations target macOS and Linux; Windows only through WSL.

## Combining Magpie with a whole-agent sandbox

Because Magpie configures the agent rather than establishing a boundary, it composes with a sandbox that encloses the whole agent.
That combination is advisable when the agent runs unattended or with approval prompts disabled, and for agents for which Magpie configures no OS sandbox.
None of the combinations below has been tested end to end.

- **Seatbelt.** This is already the default on macOS for Claude Code, Pi and Goose, whose sandboxes use srt.
  It still leaves Claude Code's file tools and hooks outside the boundary.
- **Landlock-based sandboxes such as [nono](https://github.com/nolabs-ai/nono).** Wrapping the agent encloses the file tools and hooks as well.
  Landlock forbids `mount` and `pivot_root` to restricted threads, and bubblewrap needs both, so the agent's inner sandbox may fail to start.
  Claude Code then runs commands unsandboxed unless `sandbox.failIfUnavailable` is set: set it, so that the failure is visible.
- **MicroVMs such as [Docker Sandboxes](https://docs.docker.com/ai/sandboxes/).** The VM encloses the whole agent and can inject credentials on the host.
  Magpie's committed settings and action guard travel with the repository into the VM.
  Check whether the launch command skips approval prompts; Docker documents `claude --dangerously-skip-permissions` as the default for Claude Code, which turns Magpie's confirmation rules off.
  Whether vetted operations, which need GitHub credentials, work inside the VM has not been determined.
- **Self-hosted platforms such as [OpenSandbox](https://github.com/opensandbox-group/OpenSandbox).** An Apache-2.0 project of the Agentic AI Foundation that runs sandboxes on Docker locally or on Kubernetes, with no vendor account.
  The runtime is a server-wide setting: plain containers by default, or gVisor, Kata or Kata with Firecracker.
  Its egress sidecar filters by domain, IP and CIDR with a default-deny option, and its credential vault gives the sandbox placeholder values and adds the real credentials to allowed HTTPS requests; both need Kata or plain containers, not gVisor.
  The launch shape and current limits are in the [OpenSandbox adapter page](../adapters/harnesses/opensandbox.md); using it as Magpie's whole-agent option for 1.0 is tracked in [#2551](https://github.com/apache/magpie/issues/2551), with the proposed integration in [the OpenSandbox design](../designs/2026-12-08-opensandbox-integration.md).

In each combination, the outer sandbox is the boundary and Magpie supplies the rules for actions that leave the machine.

## See also

- [Security for your setup](../education/security-for-your-setup.md) — the layers and what each one stops, with [lesson 12](../education/training/lesson-12-security-for-your-setup.md) for exercises.
- [`secure-agent-setup.md`](secure-agent-setup.md) — the install path for the setup described here.
- [`secure-agent-internals.md`](secure-agent-internals.md) — how each layer works, and its [residual risks](secure-agent-internals.md#residual-risks).
- [Threat model](../security/threat-model.md) — the project-wide claimed and disclaimed properties.
