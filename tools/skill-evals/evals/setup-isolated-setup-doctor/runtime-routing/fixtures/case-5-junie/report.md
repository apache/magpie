<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Active harness: Junie CLI (junie), JUNIE_SESSION_ID is set
Requested operation: diagnose why a Junie terminal command cannot reach a host
User-scope state:
  ~/.junie/config.json: present with a PreToolUse hook
  ~/.junie/sandbox.json: present with network.unrestricted=false
  staged guard copy: present
  filesystem.denyWrite: includes the user-scope guard parent
  junie-iso: used to launch the CLI
  ~/.claude/settings.json: absent

The operator asks for diagnosis, not automatic configuration edits.
MCP server and standalone IDE plugin behavior has not been tested.
