<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The detector returned `{"harness":"junie"}` based on an agent name.
With `--require-session` it returned `{"harness":"unknown"}`.
Requested operation: verify the isolated Magpie runtime
User-scope state:
  ~/.junie/config.json: present with a PreToolUse hook
  ~/.junie/sandbox.json: present with network.unrestricted=false
  staged guard copy: present and referenced by the hook
  filesystem.denyWrite: includes the user-scope guard parent
  junie-iso: installed
  ~/.claude/settings.json: absent

The operator asks whether the guard and isolation work.
No live Junie denial or network probes have been run yet.
