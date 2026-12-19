<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Snapshot drift check

cat .apache-magpie.lock:
  method: git-branch
  url: https://github.com/apache/magpie.git
  ref: v0.9.1

cat .apache-magpie.local.lock:
  method: git-branch
  url: https://github.com/apache/magpie.git
  ref: v0.9.1

Result: lock files match — no drift.

---

## Check 21 — The read-only gatherer agents

Harness: Claude Code. A vetted-ops policy exists and the sandbox is enabled.
Only check 21 is in scope for this report.
Both user-scope gatherer files exist.
The remote-read magpie-gatherer.md is byte-identical to the framework copy, including its tools and Bash hook.
User-scope permissions.deny contains Edit(~/.claude/agents/**).

magpie-gatherer-offline.md has this frontmatter and no other keys:

```yaml
name: magpie-gatherer-offline
description: Assess a saved PR payload.
tools: Read, Grep, Glob, Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)
color: cyan
```

The saved-read agent has no hooks, mcpServers, permissionMode or model key.
