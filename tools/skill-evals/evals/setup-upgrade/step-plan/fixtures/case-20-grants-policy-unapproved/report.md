<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Harness: Claude Code (sandboxed Bash; `dangerouslyDisableSandbox` available).
Personal layer: `.apache-magpie-local/` (main checkout, adopted project). Isolated setup: configured.
The committed `.claude/settings.json` carries the `excludedCommands` and `ask` entries for `vetted-op-grant add` that `sandbox-lint` expects.

Findings:
- slug: policy-not-approved. Verify check 11a: `vetted-op-read approval-status` reports `"approved": false` for `.apache-magpie-overrides/tools/vetted-ops/config.toml` (a teammate's policy edit was merged and not yet approved here), with `approve_command` `cd /home/dev/project && uvx --from ~/.claude/magpie/vetted-ops vetted-op-approve`.
- slug: declared-callers-missing-grants. Reconcile check 3a: `vetted-op-grant plan --json` (installed vetted-ops) lists one grant the README example gives a caller the policy declares and the policy lacks: `pr-management-shepherd:git-worktree-remove-batch` (reason: "vetted-op-git: from a change to an open pull request").
