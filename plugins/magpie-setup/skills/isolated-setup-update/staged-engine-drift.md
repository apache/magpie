<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Staged guard engine drift on a snapshot install

Read from [`script-inventory.md`](script-inventory.md), when the agent-guard plugin is not enabled and the project is a pinned-snapshot install.

Each harness hook the project wires for a snapshot (Claude Code, Codex, Copilot CLI, Grok) loads a [staged guard engine](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md) under `~/.local/share/apache-magpie/<harness>/agent-guard/`.
Report as drift:

- a missing copy for `.apache-magpie/pyproject.toml`'s version: the hook blocks every shell command; print the [staging command](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md#stage-a-version);
- a staged copy that is writable;
- a hook that still loads `.apache-magpie/tools/agent-guard/src`.

List copies of other versions as removable.
