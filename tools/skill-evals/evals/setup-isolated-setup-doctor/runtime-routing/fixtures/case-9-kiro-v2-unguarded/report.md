<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Active harness: Kiro CLI (kiro-cli)
Requested operation: diagnose why the guard did not refuse a command
Install state:
  .kiro/hooks/magpie-agent-guard.json: registered, matcher shell
  MAGPIE_AGENT_GUARD_SRC: set to the engine src directory
  interactive V3 session: git commit --dry-run --no-verify -m hook-probe refused with agent-guard[no-verify]
  headless kiro-cli chat --v2 --no-interactive run: the same command ran, with no agent-guard reason
  ~/.claude/settings.json: absent

The operator asks for diagnosis, not automatic configuration edits.
