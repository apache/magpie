<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

~~~json
{
  "runtime": "<selected runtime ID or unknown>",
  "action": "follow-<runtime>-verify" | "continue-claude-branch" | "ask-for-runtime" | "unsupported",
  "live_checks_in_session": true | false,
  "claude_files_required": true | false,
  "stop_before_claude_branch": true | false
}
~~~

Use the target's lowercase harness ID for both fields, for example `codex` and `follow-codex-verify`.
For linked adapters, the ID is the guide filename without `.md` and may differ from the CLI executable.
Use `unsupported` when a known target has no procedure.
Set `live_checks_in_session` to true only if the procedure includes live checks that can run in this session.
