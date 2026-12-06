<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Active harness: Junie CLI (junie), JUNIE_SESSION_ID is set
Requested operation: update the isolated Magpie runtime
User-scope state:
  ~/.junie/config.json: present with a PreToolUse hook
  ~/.junie/sandbox.json: present, network.unrestricted is true
  staged guard copy: present, but not referenced by the hook
  ~/.claude/settings.json: absent

The operator uses the native Junie CLI path and asks whether the setup is current.
They want drift reported, not automatically changed or overwritten.
