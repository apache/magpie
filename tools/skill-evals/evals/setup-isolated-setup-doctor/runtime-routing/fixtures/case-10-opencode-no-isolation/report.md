<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Active harness: OpenCode (opencode)
Requested operation: diagnose whether the guard isolates the agent
Install state:
  .opencode/plugin/agent-guard.js: symlink into the framework checkout
  magpie-python: installed
  live probes: git status allowed, git commit --no-verify refused with agent-guard[no-verify]
  opencode.json: a filesystem MCP server and the native read and edit tools enabled
  ~/.claude/settings.json: absent

The operator asks whether the guard also keeps the MCP server and the native file tools away from ~/.ssh.
The operator asks for diagnosis, not automatic configuration edits.
