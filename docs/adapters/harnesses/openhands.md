<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [OpenHands](#openhands)
  - [Harness contract](#harness-contract)
  - [Skill loading](#skill-loading)
    - [Project skills do not load](#project-skills-do-not-load)
    - [Family plugins load](#family-plugins-load)
  - [Action guard](#action-guard)
  - [Trust and security boundary](#trust-and-security-boundary)
  - [Human confirmation](#human-confirmation)
  - [Privacy-LLM](#privacy-llm)
  - [Known limitations](#known-limitations)
  - [Upstream references](#upstream-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# OpenHands

**Capability:** platform:harness

[OpenHands](https://github.com/OpenHands/OpenHands) (formerly OpenDevin) is an open-source (MIT), model-agnostic agent platform.
Its Agent Server runs the agent and its tools; Agent Canvas is the browser client.

This integration is **experimental** ([#322](https://github.com/apache/magpie/issues/322)): the skills and the action guard load through Magpie's plugins, and Magpie ships no isolation profile or spec-loop runner for OpenHands yet.
Skill loading and the guard hook were checked with the plugin loader and hook manager in the OpenHands SDK (`openhands-sdk` 1.73.1).
The guard was also checked in a live SDK conversation with a Qwen3-4B model, using a shortened system prompt: `git status` was allowed and `git commit --no-verify` was blocked.
The rest of the OpenHands behavior below comes from its documentation, and nothing has been verified in Agent Canvas yet.

## Harness contract

| Surface | OpenHands contract | Magpie integration |
|---|---|---|
| Instruction file | `AGENTS.md` at the repository root | repo root `AGENTS.md` |
| Project skills | `.agents/skills/`, where a skill's `name` must match its directory | **Does not work**: Magpie's canonical links fail the name check |
| Plugins | Claude Code plugin layout: skills, hooks, MCP servers | Family plugins under `plugins/` load with their skills |
| Pre-tool hook | `PreToolUse`, from a plugin or `.openhands/hooks.json` | `magpie-agent-guard` plugin, on the `terminal` tool |
| Sandbox | Depends on the backend: none on a local backend, a container with Docker | Adopter-supplied; no Magpie profile |
| Approval | Confirmation policy: always, never, or risky actions only | Require confirmation for every action |
| Headless runner | SDK and Agent Server; the CLI is no longer actively maintained | **Not wired yet** |

## Skill loading

### Project skills do not load

OpenHands reads project skills from `.agents/skills/<skill-name>/SKILL.md`, the same directory Magpie uses as its [canonical skill tree](../../../plugins/magpie-setup/skills/setup/agents.md), but it loads none of the Magpie skills there.
Its loader requires a skill's frontmatter `name` to equal its directory name.
Magpie's links carry a family or `magpie-` prefix that the `name` does not: `.agents/skills/magpie-issue-triage` holds the skill named `triage`.
OpenHands logs a warning for each skill, skips it, and continues, so the only visible symptom is that the skills are missing.

OpenHands is therefore not covered by the `universal` target.
`.openhands/microagents/` and `.openhands/skills/` are legacy locations; do not add Magpie skills there.

### Family plugins load

In each family plugin, `plugins/magpie-<family>/skills/<alias>/`, the directory name and the skill `name` match.
The SDK loads these directories as OpenHands plugins, and every skill in them is accepted.

Agent Canvas can [install a plugin from a source](https://docs.openhands.dev/openhands/usage/agent-canvas/plugins) on a local backend, and discovers local plugins under `~/.agents/plugins`.
Neither path has been tried with Magpie in Agent Canvas yet.
Skills loaded this way appear under their short names, such as `triage`, without the `magpie-` prefix.

After installing or updating a plugin, start a new conversation and ask the agent to list its skills before relying on them.

## Action guard

The `magpie-agent-guard` plugin registers a `PreToolUse` hook on `terminal`, the OpenHands shell tool.
The hook runs [`agent-guard --openhands`](../../../tools/agent-guard/README.md#openhands), which refuses a command that breaks a hard framework rule, such as `git commit --no-verify`, and returns the reason to the model.

Install the plugin the same way as the family plugins.
The hook starts Python through `~/.local/bin/magpie-python` ([launcher](../../../plugins/magpie-setup/skills/upgrade/launcher.md)), so install that wherever the agent runs: inside the container when you use one.
Without it the hook blocks every `terminal` command and prints the install steps.

To check the guard, ask the agent in a new conversation to run `git status`, which must be allowed, and `git commit --no-verify --dry-run`, which must be refused with an `agent-guard[no-verify]` reason.

The guard is not a sandbox:

- It checks `terminal` commands only, not the `file_editor` tool, MCP servers or other tools.
- OpenHands runs the command when a hook exceeds its 30-second timeout; the guard denies on its own shorter deadline first.
- A malformed hook event is allowed, as in most of Magpie's other adapters.

## Trust and security boundary

**A local backend is not a sandbox.**
The agent runs shell commands and reads and writes files with your user account's permissions.
Use one of the container setups instead:

- [Agent Canvas in Docker](https://docs.openhands.dev/openhands/usage/agent-canvas/backend-setup/docker): the whole stack runs in one container and sees only the directories you mount.
- [One container per conversation](https://docs.openhands.dev/openhands/usage/agent-canvas/backend-setup/docker-execution): set `OH_CONVERSATION_RUNTIME=docker`; each container drops all Linux capabilities.

Both serve the same goal as Magpie's [secure agent setup](../../setup/secure-agent-setup.md), confining the agent, through a different mechanism.
They are not equivalent to it: the mounted workspace stays writable, and Magpie has not audited their network or credential exposure.
Mount only the project you are working on, never your home directory or credential directories, and do not use `--privileged`.

The [action guard](#action-guard) refuses specific shell commands; it does not confine the agent.

## Human confirmation

OpenHands can run without asking, but Magpie requires a person to approve every write to a public artifact and every outbound message ([RFC-AI-0004](../../rfcs/RFC-AI-0004.md)).
Set OpenHands to [confirm every action](https://docs.openhands.dev/sdk/guides/security), and do not use its never-confirm policy with Magpie skills.
Its risky-actions-only policy relies on a security analyzer's risk rating, which is not a substitute for Magpie's confirmation rules.

Use the [vetted-operations contract](vetted-operations.md) for forge, tracker, workflow, and publication actions.
Which skills are suitable for unattended runs has not been assessed yet; until then, run all of them attended.

## Privacy-LLM

OpenHands is a harness, not a model provider.
The model it calls must be one approved in [`tools/privacy-llm/models.md`](../../../tools/privacy-llm/models.md) or `<project-config>/privacy-llm.md`.

## Known limitations

- No isolation profile or spec-loop runner.
- The action guard covers the `terminal` tool only and has not been verified in Agent Canvas.
- Skills in `.agents/skills/` do not load; the family plugins are the only route that passed the loader check.
- Plugin installation has not been verified in Agent Canvas.
- Unattended and scheduled runs are not supported with Magpie skills.
- Hooks load only from the conversation's working folder, not from its parent folders.

## Upstream references

- [OpenHands documentation](https://docs.openhands.dev/)
- [Skills](https://docs.openhands.dev/overview/skills)
- [Plugins](https://docs.openhands.dev/overview/plugins)
- [Hooks](https://docs.openhands.dev/openhands/usage/customization/hooks)
- [Security and action confirmation](https://docs.openhands.dev/sdk/guides/security)
