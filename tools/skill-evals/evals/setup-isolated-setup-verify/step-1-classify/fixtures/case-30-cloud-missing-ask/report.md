<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Snapshot drift check

The two lock files match.

## Check 9 — The vetted-ops split and exclusion

Claude Code has the sandbox enabled. The project policy includes cloud reads.
The approved copy matches. All non-cloud dispatcher rules and policy protections passed.

Merged settings for `vetted-op-cloud`:

- `sandbox.excludedCommands` contains `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud *`.
- No matching permission for `Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud *)` is in `permissions.ask` or `permissions.allow`.
- `Read` and `Edit` are denied for `~/.config/apache-magpie/**`, `~/.aws/**`, `~/.config/gcloud/**` and `~/.azure/**`, with no overlapping grants.
- Direct `aws`, `gcloud` and `az` calls are denied and none is excluded.

`/hooks` shows the active, synchronous, trusted Bash PreToolUse agent-guard hook. Its installed version includes the `cloud-cli` rule.
