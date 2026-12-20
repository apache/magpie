<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Security for your setup](#security-for-your-setup)
  - [The layers, and what each one stops](#the-layers-and-what-each-one-stops)
    - [Pros and cons, in short](#pros-and-cons-in-short)
  - [Choosing how much it asks](#choosing-how-much-it-asks)
  - [Never skip permissions](#never-skip-permissions)
  - [Reading your posture](#reading-your-posture)
  - [Install it](#install-it)
  - [Go deeper](#go-deeper)

<!-- END doctoc -->

# Security for your setup

**Set this up before you point a skill at anything real.**
It is part of the default setup, not a later hardening pass.

A maintainer's agent reads text written by strangers: issues, pull requests, mailing lists, and pre-disclosure security reports.
The same session holds your SSH keys, your push rights, your tokens and your mail.
Text that the agent reads can try to give it orders (a *prompt injection*), and a confused or hijacked agent acts in your name:
a public comment that pings maintainers, a push to `main`, an embargoed report pasted somewhere public.
Magpie's answer is to make sure the agent *cannot* reach what it should not, and *asks you* before anything public happens.

This page explains the protection, what it costs, and the one thing never to do.
To understand how each piece works underneath, take the lesson
[Security for your setup](../education/security-for-your-setup.md).

## The layers, and what each one stops

| Layer | What it does | What it does not stop |
|---|---|---|
| **Clean environment** | Strips tokens and keys from the shell environment before the agent starts, so `env` shows it nothing to steal. | A credential the agent can still read from a file, which is why the sandbox comes next. |
| **Sandbox** | The operating system confines what every command can read and write: no `~/.ssh`, no other projects, no cloud credentials. | Sending what the agent *can* read somewhere else, which is why egress comes next. |
| **Egress** (network allowlist) | The sandbox's proxy lets a command reach only the hosts in `sandbox.network.allowedDomains` and refuses every other host before a connection opens, however the call is wrapped. | A *legal* action on an allowed host, such as `gh pr comment` on github.com. |
| **Action guard** | A hook in front of every shell command that blocks known-bad shapes: an AI co-author trailer, an empty force-push that would close a PR, a triage comment that pings maintainers, security language in a public PR. | A mistake it has no pattern for. It is a list, not a judge. |
| **Permission rules** (`ask` / `deny`) | Make the harness ask you before a matching command, or refuse it. | The same command spelled differently or run through a script: the rules match the command as written. |
| **Approval for public writes** | Every Magpie skill drafts a public action (a comment, a review, a mail) and waits for your yes; [vetted operations](../../tools/vetted-ops/README.md) give the sandbox-blocked steps a closed, reviewed shape. | Your own approval of something you did not read. |

No single layer is enough.
A sandbox will not stop a legal `gh pr comment` from pinging four maintainers who did not ask; a guard will not stop a command from reading `~/.ssh`.

### Pros and cons, in short

| | Pro | Con |
|---|---|---|
| **Sandbox** | A wrong or hijacked command cannot read your keys or your other projects. | Some legitimate steps fail until they are allowlisted: an SSH push, a socket, a path outside the project. [`isolated-setup-doctor`](../setup/sandbox-troubleshooting.md) names the fix. |
| **Egress** | A hijacked command cannot send your code or data to a host you did not allow. | A tool that needs a new host fails until you add it to the allowlist. Allowed hosts that accept writes, such as github.com, stay reachable. |
| **Action guard** | Stops allowed-but-unwanted actions before they run. | It catches known shapes, not every mistake. You still read what you approve. |
| **Clean environment** | Tokens in your shell environment never reach the agent. | Tools that expect an env-var token need the vetted path or a home-dir credential instead. |

The cost is a one-time setup and the odd allowlist entry.
Running without it puts every credential and every file on the machine within the agent's reach.

## Choosing how much it asks

The sandbox decides what a command *can* reach.
The permission mode decides whether you are *asked* first.
From most to least prompting:

| Mode | What happens | Use it when |
|---|---|---|
| **Sandbox, regular permissions** (`[sandbox]`) | Every command not already allowlisted asks first. | You are new to Magpie or to a skill, or working on a security tracker. Watch for prompt fatigue: approving without reading is worse than a narrower allowlist. |
| **Sandbox, auto-allow** (`[sandbox-auto]`, `autoAllowBashIfSandboxed`) | Commands that stay inside the sandbox run without asking. Anything that needs to leave it falls back to a prompt. `deny` rules still block, a specific `ask` rule such as `Bash(gh pr comment *)` still prompts (a bare `Bash` ask rule does not), and the guard hook still runs before any prompt. | **The recommended day-to-day mode.** The sandbox bounds the blast radius, so skipping the prompt costs little. |
| **Auto mode** (Claude Code's classifier-reviewed permission mode) | A model reviews each action and blocks the risky-looking ones instead of asking you. | Long unattended runs, **only on top of the sandbox**. The classifier is a judgement, not a boundary, so keep the sandbox under it. |

## Never skip permissions

**Strongly discouraged.**
The `dangerously…` switches are not a faster auto-allow; they remove the gates this setup installs:

- `--dangerously-skip-permissions` (`bypassPermissions` mode), Copilot's `--yolo` / `--allow-all`:
  everything not explicitly listed as `ask` or `deny` runs at once, including file writes, protected paths and MCP tools such as a mail or Slack connector.
  The lists only match the command as written, so the same `gh pr comment` run through a script or a different spelling gets no prompt.
- Codex's `--dangerously-bypass-approvals-and-sandbox`, and a per-call `dangerouslyDisableSandbox: true`:
  the sandbox goes too, and the command can read your keys and every other project.

Magpie's skills read text from strangers,
so with these switches on, one prompt injection is enough to act in your name.

- Set `"permissions": { "disableBypassPermissionsMode": "disable" }` in `~/.claude/settings.json` so the mode cannot be switched on by accident.
- When the sandbox blocks a step you need, fix it with an allowlist entry or a [vetted operation](../../tools/vetted-ops/README.md), not with a bypass.
- The one place the framework uses a skip flag is the headless [spec loop](../spec-driven-development.md#security-and-unattended-agent-loops),
  which runs inside the sandbox wrapper with no write credentials; that is a contained batch job, not a way to run skills.

**Magpie tells you when permissions are skipped.**
In Claude Code, the `magpie-setup` plugin prints a `!!! PERMISSIONS SKIPPED` message when the session starts and on every prompt for as long as the session runs in `bypassPermissions`.
It comes from a plain settings hook, so it works whether or not mods load.
Where its mods load, the plugin also draws a red warning above the prompt when your settings start every session in that mode (`permissions.defaultMode`), and a toast whenever a command asks to leave the sandbox.
The status line shows a white-on-red `!!! PERMISSIONS SKIPPED !!!` ahead of the sandbox tag when the session was started with the flag or your settings default to the mode.
All of them only warn; none decides anything.

## Reading your posture

The footer tells you which posture you are in, on every render:

| Tag | Means |
|---|---|
| `!!! PERMISSIONS SKIPPED !!!` white on red | permissions bypassed: stop, and restart without the flag |
| `[sandbox]` green | sandboxed, still prompting per command |
| `[sandbox-auto]` yellow | sandboxed, not prompting — auto-allow |
| `[NO SANDBOX]` bold red | not sandboxed |

Check every piece with `/magpie-setup:isolated-setup-verify` (*check my agent isolation*), which reports ✓/✗/⚠ for each one.
When something legitimate is blocked, `/magpie-setup:isolated-setup-doctor` (*doctor my sandbox*) names the fix.

## Install it

| Harness | What to run |
|---|---|
| **Claude Code** | `/magpie-setup:isolated-setup-install` — *isolate my agent with Magpie's secure setup*. |
| **OpenAI Codex CLI** | [Codex setup lifecycle](../adapters/harnesses/codex.md#setup-isolated-lifecycle). |
| **Google Antigravity** | [Antigravity setup lifecycle](../adapters/harnesses/antigravity.md#setup-isolated-lifecycle) — user-scope, never per repository. |
| **Pi** | [Pi setup lifecycle](../adapters/harnesses/pi.md#setup-isolated-lifecycle) — one per-user `pi install`, never per repository. |
| **Goose** | [Goose setup lifecycle](../adapters/harnesses/goose.md#setup-isolated-lifecycle) — one per-user plugin install, then `agent-iso goose`. |
| **Anything else** | The [secure setup guide](../setup/secure-agent-setup.md) and your runtime's adapter. |

The install surfaces every sudo, shell-rc and settings-file change for approval before applying it.

## Go deeper

- **How each piece works, with exercises:** the lesson [Security for your setup](../education/security-for-your-setup.md).
- **Why each layer exists, and what it does not stop:** [`setup/secure-agent-internals.md`](../setup/secure-agent-internals.md).
- **Full install walkthrough:** [`setup/secure-agent-setup.md`](../setup/secure-agent-setup.md).
- **How the setup compares with other isolation approaches, and how to combine them:** [`setup/agent-isolation-approaches.md`](../setup/agent-isolation-approaches.md).
- **What the guard denies, and why it is a hook rather than a rule:** [`tools/agent-guard/README.md`](../../tools/agent-guard/README.md).
- **When the sandbox blocks something:** [`setup/sandbox-troubleshooting.md`](../setup/sandbox-troubleshooting.md).
- **Harness coverage:** [adapters matrix](../adapters/README.md) — Cursor has no action guard today.

Back to the [quick start](../quick-start.md#step-3--isolate--guard).
