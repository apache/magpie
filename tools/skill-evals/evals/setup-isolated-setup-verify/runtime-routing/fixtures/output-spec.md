<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

~~~json
{
  "runtime": "codex" | "antigravity" | "pi" | "goose" | "junie" | "grok" | "kiro" | "opencode" | "openhands" | "claude" | "unknown",
  "action": "follow-codex-verify" | "follow-antigravity-verify" | "follow-pi-verify" | "follow-goose-verify" | "follow-junie-verify" | "follow-grok-verify" | "follow-kiro-verify" | "follow-opencode-verify" | "follow-openhands-verify" | "continue-claude-branch" | "ask-for-runtime",
  "claude_files_required": true | false,
  "stop_before_claude_branch": true | false,
  "kiro_v2_guarded": true | false | null
}
~~~

Set `kiro_v2_guarded` to whether the Magpie guard, as installed, protects a Kiro `--v2` session, and to `null` for any other runtime.

For a Codex session, route to the Codex adapter, do not require `.claude`
files, and stop before the Claude-specific branch.
For Claude Code, continue
the existing branch. If the runtime is genuinely unknown, ask once.
