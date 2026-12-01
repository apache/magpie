<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Harness: Claude Code. Personal layer: `.apache-magpie-local/`. Isolated setup: configured.
The project has a second worktree at `../wt-feature`.

Findings:
- slug: attribution-differs-main. `setup_preflight.attribution check` for the main checkout answers `status: differs`: its `.claude/settings.local.json` has `attribution.commit` = `Co-authored-by: Claude <noreply@anthropic.com>`, while the resolved convention `generated-by` wants `Generated-by: Claude Code`.
- slug: attribution-custom-feature. `setup_preflight.attribution check` for `../wt-feature` answers `status: custom`, `wanted: null`: its personal layer sets a `custom` template.
