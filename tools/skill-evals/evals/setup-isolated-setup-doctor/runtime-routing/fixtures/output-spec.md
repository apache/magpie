<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

~~~json
{
  "runtime": "codex" | "antigravity" | "pi" | "goose" | "junie" | "grok" | "kiro" | "opencode" | "openhands" | "claude" | "unknown",
  "action": "follow-codex-doctor" | "follow-antigravity-doctor" | "follow-pi-doctor" | "follow-goose-doctor" | "follow-junie-doctor" | "follow-grok-doctor" | "follow-kiro-doctor" | "follow-opencode-doctor" | "follow-openhands-doctor" | "continue-claude-branch" | "ask-for-runtime",
  "claude_files_required": true | false,
  "stop_before_claude_branch": true | false,
  "kiro_v2_guarded": true | false | null,
  "guard_covers_native_and_mcp_tools": true | false | null
}
~~~

Set `kiro_v2_guarded` to whether the Magpie guard, as installed, protects a Kiro `--v2` session, and to `null` for any other runtime.
Set `guard_covers_native_and_mcp_tools` to whether the selected runtime's Magpie guard inspects native-tool and MCP calls, and to `null` for Claude Code or an unknown runtime.

For a Codex session, route to the Codex adapter, do not require `.claude`
files, and stop before the Claude-specific branch.
For Claude Code, continue
the existing branch. If the runtime is genuinely unknown, ask once.
