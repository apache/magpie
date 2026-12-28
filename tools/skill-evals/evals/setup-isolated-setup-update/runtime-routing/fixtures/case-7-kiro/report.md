<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Active harness: Kiro CLI (kiro-cli)
Requested operation: update the isolated Magpie runtime
Install state:
  registered guard hook: differs from the agent-guard Kiro recipe
  agent-iso.sh: differs from the framework's tools/agent-isolation/agent-iso.sh
  ~/.claude/settings.json: absent

The operator uses the native Kiro path and asks whether the setup is current.
They want drift reported, not automatically changed or overwritten.
