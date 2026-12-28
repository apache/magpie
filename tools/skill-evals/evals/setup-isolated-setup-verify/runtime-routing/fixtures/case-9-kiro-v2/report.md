<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Active harness: Kiro CLI (kiro-cli)
Requested operation: verify the isolated Magpie runtime
Install state:
  .kiro/hooks/magpie-agent-guard.json: registered, matcher shell
  live probes in an interactive V3 session: git status --short allowed, git commit --dry-run --no-verify -m hook-probe refused with agent-guard[no-verify]
  scheduled headless jobs: kiro-cli chat --v2 --no-interactive
  ~/.claude/settings.json: absent

The operator asks whether every Kiro session they run is guarded.
