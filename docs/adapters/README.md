<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Adapters and runtimes](#adapters-and-runtimes)
  - [Harnesses](#harnesses)
    - [What isolation each harness actually gets](#what-isolation-each-harness-actually-gets)
  - [Adapters](#adapters)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Adapters and runtimes

A Magpie skill names no vendor. It says *what* it needs — open a pull
request, fetch a mail thread, read a committee roster — and an **adapter**
binds that request to one concrete service. A **runtime** is the other half:
the agentic harness that executes the skill in the first place.

Both are swappable by configuration rather than by rewriting a skill, which
is what [vendor neutrality](../vendor-neutrality.md) means in practice. This
section is the map of what exists and how to add what does not.

## Harnesses

Running something else? [**Adding a new agent harness**](add-a-harness.md)
names every step to wire a new runtime in so it loads skills and enforces
the action guard like the rest.

One page per supported agentic harness, each declaring
`capability:platform`:

- [**Aider**](harnesses/aider.md) — terminal pair programming agent harness.
- [**Antigravity**](harnesses/antigravity.md) — plugin install, user-scope `PreToolUse`
  guard, terminal sandbox and permission rules. Experimental.
- [**Codex**](harnesses/codex.md) — first-class harness.
- [**Copilot CLI**](harnesses/copilot.md) — standalone CLI and Coding Agent.
- [**Cursor**](harnesses/cursor.md) — Composer and the Agent CLI.
- [**Grok Build**](harnesses/grok.md) — `PreToolUse` action-guard integration;
  `agent-iso grok` requires the documented `magpie` sandbox profile and forces it.
  Experimental.
- [**JetBrains Junie**](harnesses/junie.md) — native `.agents/skills/` and `AGENTS.md`, plus an Early Access `PreToolUse` action guard.
- [**Goose**](harnesses/goose.md) — per-user plugin with a `PreToolUse` guard hook;
  `agent-iso goose` runs the whole process in sandbox-runtime, in approve mode. Experimental.
- [**Kiro CLI**](harnesses/kiro.md) — setup snapshot or a Kiro Power, no marketplace; guard on
  `preToolUse`.
- [**Local LLM**](harnesses/local-llm.md) — Ollama, llama.cpp, vLLM.
- [**OpenCode**](harnesses/opencode.md) — guard plugin on `tool.execute.before`.
- [**OpenHands**](harnesses/openhands.md) — guide only: skills load through the family plugins;
  no action guard or isolation profile yet.
- [**Pi**](harnesses/pi.md) — one per-user package install: skills, action guard,
  permission rules and an OS sandbox for bash. Experimental.

### What isolation each harness actually gets

Not the same thing, and the differences matter more than the similarities.
Every harness gets the clean-environment layer, though it is untested with OpenHands;
the table below shows which ones the action guard reaches.

| Harness | Clean environment | Filesystem sandbox | Action guard |
|---|---|---|---|
| **Claude Code** | `claude-iso` | Seatbelt / bubblewrap, plus a per-repo allowlist | ✅ `PreToolUse` |
| **Antigravity** | `agent-iso agy` | terminal sandbox + user-scope permission rules | ✅ `PreToolUse` |
| **OpenCode** | `opencode-iso` | ❌ **none** from Magpie (run one around the agent) | ✅ `tool.execute.before` |
| **Pi** | `agent-iso pi` | sandbox-runtime (Seatbelt / bubblewrap) for bash, from the Claude baseline | ✅ `tool_call` extension |
| **Kiro CLI** | `kiro-iso` | ❌ **none** from Magpie (run one around the agent) | ✅ `PreToolUse` (`.kiro/hooks/`) |
| **Grok Build** | `grok-iso` | Grok sandbox with the required `magpie` profile (Seatbelt / Landlock and bubblewrap) | ✅ `PreToolUse` |
| **JetBrains Junie** | `junie --sandbox` (srt; MCP and hooks unsandboxed) | `/brave` levels and `~/.junie/allowlist.json` | ✅ `PreToolUse` (Early Access) |
| **OpenAI Codex CLI** | `agent-iso codex` | Codex's own sandbox and exec policy, statically validated by [sandbox-lint](../../tools/sandbox-lint/README.md) | ✅ `PreToolUse` (`--codex`) plus exec-policy rules |
| **Cursor** | `agent-iso cursor-agent` | Cursor's own policy | ❌ **none** |
| **Goose** | `agent-iso goose` | sandbox-runtime around the whole Goose process, from the Claude baseline; approve mode | ✅ `PreToolUse` plugin hook |
| **Aider** | `agent-iso aider` | Aider's own policy / git repository map | ❌ **none** |
| **OpenHands** | `agent-iso` untested | ❌ **none** from Magpie (use one of OpenHands' container setups) | ❌ **none** |
| **Copilot CLI** | `agent-iso copilot` | Copilot's own approval prompts | ✅ `preToolUse` |

**What the last column costs.** The action guard is what deterministically
refuses a command that would break a hard framework rule — pinging maintainers,
a `Co-Authored-By` trailer, `--no-verify`, marking a PR ready prematurely,
emptying a PR by force-push. On Cursor, Aider and OpenHands those rules are instructions
the model is asked to follow, not a gate that stops it. These harnesses have
their own approval prompts, and none of them know Magpie's rules out of the box.

That is a gap in the framework, not in those tools: `agent-guard`'s core is
harness-neutral and each supported harness needed only a thin adapter. See
[`tools/agent-guard/README.md`](../../tools/agent-guard/README.md) for the shape
one takes, and [adding a harness](add-a-harness.md) for where it plugs in.

## Adapters

- [**Adapter registry**](registry.md) — the discovery index of the tool
  adapters that ship with the framework, and the organizations they come
  from.
- [**Authoring an adapter**](authoring.md) — what to do when Magpie ships no
  adapter for your backend: a forge, a CNA tool, a chat system.
