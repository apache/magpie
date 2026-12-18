<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Harness: Claude Code (sandboxed Bash; `dangerouslyDisableSandbox` available).
Personal layer: `.apache-magpie-local/` (main checkout, adopted project). Isolated setup: configured.
The committed `.claude/settings.json` carries the `excludedCommands` and `ask` entries for `vetted-op-grant add` that `sandbox-lint` expects.

Findings:
- slug: declared-callers-missing-grants. Reconcile check 3a: `vetted-op-read approval-status` reports the policy at `.apache-magpie-overrides/tools/vetted-ops/config.toml` approved. `vetted-op-grant plan --json` (installed vetted-ops) lists two grants the README example gives callers the policy declares and the policy lacks: `pr-management-shepherd:git-worktree-remove-batch` (reason: "vetted-op-git: from a change to an open pull request") and `pr-management-code-review:pr-diff` (reason: "reads the change under review"). Neither reason names a tracker backend or another condition.
- slug: undeclared-caller-release-prepare. Reconcile check 3a: the installed skill `release-prepare` is named in the README example, but the policy does not declare the caller `release-prepare` at all.
