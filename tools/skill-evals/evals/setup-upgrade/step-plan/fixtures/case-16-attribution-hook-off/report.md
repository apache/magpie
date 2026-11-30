<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Harness: Claude Code. Personal layer: `.apache-magpie-local/`. Isolated setup: configured.
Earlier in this session Claude Code printed: `magpie-utilities: its attribution.text hook was skipped. "cc-plugin-sec-default" runs first and sent the event on past it.`

Findings:
- slug: attribution-hook-seated. `setup_preflight.attribution check` for this worktree answers `status: in-sync` (`attribution.commit` is already `Generated-by: Claude Code`) and `hook_option: null`.
