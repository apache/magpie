<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# The adversarial-review and cve-tool exclusions

Read from [`SKILL.md` → The vetted-ops split and exclusion](SKILL.md#the-vetted-ops-split-and-exclusion) whenever the `magpie-adversarial-review` or `magpie-security-tools` plugin is installed.

Both tools run outside the sandbox through a launcher, which runs uv on a cache sandboxed commands cannot write.
**An entry that starts either tool with `uvx` is a must-fix**: that form runs on `~/.cache/uv`, which a sandboxed command can change.
The skills no longer use it, so until the entry is replaced their runs also stay in the sandbox and fail.

Read every scope's settings, and propose each replacement that applies, old line and new line:

| Where | Old | New |
|---|---|---|
| `sandbox.excludedCommands` | `uvx --from ~/.claude/magpie/adversarial-review adversarial-review *` | `~/.claude/magpie/adversarial-review/launcher/adversarial-review *` |
| `sandbox.excludedCommands` | `uvx --from ~/.claude/magpie/security-tools/cve-tool cve-tool *` | `~/.claude/magpie/security-tools/cve-tool/launcher/cve-tool *` |
| `permissions.ask` | `Bash(uvx --from ~/.claude/magpie/security-tools/cve-tool cve-tool *)` | `Bash(~/.claude/magpie/security-tools/cve-tool/launcher/cve-tool *)` |

Replace, never add beside: the old line must go.
`permissions.deny` must also carry `Edit(~/.local/share/apache-magpie/**)`, which keeps the launchers' caches out of the agent's reach.

An older entry, `uvx --from ~/.claude/plugins/cache/apache-magpie/magpie-adversarial-review/*/tools/adversarial-review adversarial-review *`, is the same must-fix with the same replacement: its `*` also matches `uv` options spliced in where the version sits.

**The caches.**
Each plugin's `SessionStart` hook creates `~/.local/share/apache-magpie/<tool>/uv-cache/current`, with `adversarial-review` or `cve-tool` as `<tool>`.
When one is missing, start a new session, or have the user run the `mkdir -p` the launcher prints in their own terminal.
A launcher that says it *ran inside the sandbox* needs the replacement above, not a `mkdir`.
