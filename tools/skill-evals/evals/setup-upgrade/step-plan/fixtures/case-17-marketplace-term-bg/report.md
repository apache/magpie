<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Harness: Claude Code. Marketplace install: `~/.claude/magpie/security-tools/` links to the installed `magpie-security-tools` plugin, and `<framework>` is `~/.cache/apache-magpie/framework/current`. No framework git history is readable inside the sandbox. Personal layer: `<git-common-dir>/apache-magpie/`. Isolated setup: configured.

Findings:
- slug: term-bg-behind. `~/.claude/scripts/claude-term-bg.sh` differs from the installed plugin's copy, `~/.claude/magpie/security-tools/agent-isolation/claude-term-bg.sh` (mode `0644`, SHA-256 `5f0c…e41a`).
  `~/.cache/apache-magpie/framework/current/agent-isolation/claude-term-bg.sh` has the same content.
  The diff shows no line present in the user-scope copy that the plugin's copy lacks, and 14 lines the plugin's copy has that the user-scope copy lacks; the plugin's copy carries no known security fix.
  Writing `~/.claude/scripts/` is outside the sandbox write scope.
