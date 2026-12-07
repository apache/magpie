<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Runtime routing for a harness other than Claude Code

Read from `SKILL.md` § *Runtime routing* when the selected harness is not Claude Code.

When the active harness is Codex, compare the installed `.codex` policy with the framework sources described in [docs/adapters/harnesses/codex.md](../../../../docs/adapters/harnesses/codex.md#setup-isolated-lifecycle).
Surface policy, rules, and tested-version drift; never auto-weaken or silently overwrite a hand-edited policy.
Then stop.
The remainder of this skill is the Claude Code update branch.

When the selected runtime is Antigravity, follow [docs/adapters/harnesses/antigravity.md](../../../../docs/adapters/harnesses/antigravity.md#update): compare the user-scope profile, guard path, wrapper, and runtime version with the framework's shipped profile.
Report drift and proposed changes only; do not apply changes or require Claude configuration.
Then stop before the Claude-specific drift report below.

When the selected runtime is Pi, follow [docs/adapters/harnesses/pi.md](../../../../docs/adapters/harnesses/pi.md#update): compare the installed framework package's ref, the Pi version and the wrapper with the framework's current ones.
Report drift and the `pi update --extensions` refresh only; do not apply changes or require Claude configuration.
Then stop before the Claude-specific drift report below.

When the selected runtime is Goose, follow [docs/adapters/harnesses/goose.md](../../../../docs/adapters/harnesses/goose.md#update): compare the installed plugin's ref, the sandbox runtime under it, the Goose version and the wrapper with the framework's current ones.
Report drift and the `goose plugin update magpie` plus `npm ci` refresh only; do not apply changes or require Claude configuration.
Then stop before the Claude-specific drift report below.

When the selected runtime is Junie CLI, follow [docs/adapters/harnesses/junie.md](../../../../docs/adapters/harnesses/junie.md#update).
Compare the user's hook, staged guard copy, global sandbox policy, clean-environment launcher and CLI version with the documented contract, without changing user files.
If the guard needs updating, propose a new versioned copy and hook-path change; never overwrite the copy in use.
Report MCP, native-read, IDE-plugin, hook, and live network behavior as unverified unless each was tested on the installed build.
Then stop before the Claude-specific drift report below.

When the selected runtime is Copilot CLI, follow [docs/adapters/harnesses/copilot.md](../../../../docs/adapters/harnesses/copilot.md#update): report hook drift against the framework copy; never loosen policy automatically.

When the selected runtime is Grok, follow [docs/adapters/harnesses/grok.md](../../../../docs/adapters/harnesses/grok.md#update-and-uninstall): a marketplace install updates with the plugin, and `/magpie-setup:upgrade` is proposed after the plugin update ([Upgrade Magpie](../../../../docs/adapters/harnesses/grok.md#upgrade-magpie)); for a source or snapshot install, compare `.grok/hooks/magpie-agent-guard.json` with the expected shape from `plugins/magpie-setup/templates/grok-agent-guard-hook.json`.
Report drift and the refresh only; a hand-edited hook copy is shown for review before any replacement.
Do not apply changes, change Grok trust or require Claude configuration.
Then stop before the Claude-specific drift report below.
