<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Runtime routing for a harness other than Claude Code

Read from `SKILL.md` § *Runtime routing* when the selected harness is not Claude Code.

A harness with no paragraph in this file is not routed yet: stop and report that, and do not continue with the Claude-specific procedure.

When the active harness is Codex, compare the installed `.codex` policy with the framework sources described in [docs/adapters/harnesses/codex.md](https://magpie.apache.org/docs/adapters/harnesses/codex/#setup-isolated-lifecycle).
Surface policy, rules, and tested-version drift; never auto-weaken or silently overwrite a hand-edited policy.
Then stop.
The remainder of this skill is the Claude Code update branch.

When the selected runtime is Antigravity, follow [docs/adapters/harnesses/antigravity.md](https://magpie.apache.org/docs/adapters/harnesses/antigravity/#update): compare the user-scope profile, guard path, wrapper, and runtime version with the framework's shipped profile.
Report drift and proposed changes only; do not apply changes or require Claude configuration.
Then stop before the Claude-specific drift report below.

When the selected runtime is Pi, follow [docs/adapters/harnesses/pi.md](https://magpie.apache.org/docs/adapters/harnesses/pi/#update): compare the installed framework package's ref, the Pi version and the wrapper with the framework's current ones.
Report drift and the `pi update --extensions` refresh only; do not apply changes or require Claude configuration.
Then stop before the Claude-specific drift report below.

When the selected runtime is Goose, follow [docs/adapters/harnesses/goose.md](https://magpie.apache.org/docs/adapters/harnesses/goose/#update): compare the installed plugin's ref, the sandbox runtime under it, the Goose version and the wrapper with the framework's current ones.
Report drift and the `goose plugin update magpie` plus `npm ci` refresh only; do not apply changes or require Claude configuration.
Then stop before the Claude-specific drift report below.

When the selected runtime is Junie CLI, follow [docs/adapters/harnesses/junie.md](https://magpie.apache.org/docs/adapters/harnesses/junie/#update).
Compare the user's hook, staged guard copy, global sandbox policy, clean-environment launcher and CLI version with the documented contract, without changing user files.
If the guard needs updating, propose a new versioned copy and hook-path change; never overwrite the copy in use.
Report MCP, native-read, IDE-plugin, hook, and live network behavior as unverified unless each was tested on the installed build.
Then stop before the Claude-specific drift report below.

When the selected runtime is Copilot CLI, follow [docs/adapters/harnesses/copilot.md](https://magpie.apache.org/docs/adapters/harnesses/copilot/#update): report hook drift against the framework copy; never loosen policy automatically.

When the selected runtime is Grok, follow [docs/adapters/harnesses/grok.md](https://magpie.apache.org/docs/adapters/harnesses/grok/#update-and-uninstall): a marketplace install updates with the plugin, and `/magpie-setup:upgrade` is proposed after the plugin update ([Upgrade Magpie](https://magpie.apache.org/docs/adapters/harnesses/grok/#upgrade-magpie)); for a source or snapshot install, compare `.grok/hooks/magpie-agent-guard.json` with the expected shape from `plugins/magpie-setup/templates/grok-agent-guard-hook.json`.
Compare the `magpie` profile in `~/.grok/sandbox.toml` with the documented contract and the installed `~/.config/apache-magpie/agent-iso.sh` with the framework's `tools/agent-isolation/agent-iso.sh`.
Report drift and the refresh only; a hand-edited hook copy or profile is shown for review before any replacement.
Do not apply changes, change Grok trust or require Claude configuration.
Then stop before the Claude-specific drift report below.

When the selected runtime is Kiro CLI, follow [docs/adapters/harnesses/kiro.md](https://magpie.apache.org/docs/adapters/harnesses/kiro/#upgrade-magpie): Kiro has no update command, so report how the installed route refreshes, and compare the installed `~/.config/apache-magpie/agent-iso.sh` with the framework's `tools/agent-isolation/agent-iso.sh` and the registered hook with the [agent-guard Kiro recipe](https://github.com/apache/magpie/blob/main/tools/agent-guard/README.md#kiro-cli).
Report whether the version the [staged engine](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md#kiro-without-a-snapshot)'s `current` names matches the installed tag, and that a newer tag is staged in the operator's own terminal with `stage-engine.sh kiro`; an engine `MAGPIE_AGENT_GUARD_SRC` names is reported as an override, not as drift.
Report drift and the refresh only; a hand-edited hook is shown for review before any replacement.
Do not apply changes or require Claude configuration.
Then stop before the Claude-specific drift report below.

When the selected runtime is OpenCode, follow [docs/adapters/harnesses/opencode.md](https://magpie.apache.org/docs/adapters/harnesses/opencode/#upgrade-magpie): report a plugin that is a copy or a dangling link instead of a symlink into the framework checkout, a plugin linked in both scopes, and wrapper drift as for Kiro.
A personal install linked from a checkout refreshes with `git pull` in that checkout; a pinned snapshot refreshes with `setup update`.
Report drift and the refresh only; do not apply changes or require Claude configuration.
Then stop before the Claude-specific drift report below.

When the selected runtime is Freehand, follow [docs/adapters/harnesses/freehand.md](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/freehand.md): compare the registered `pre_bash` hook in `~/.freehand/config.json` with the [agent-guard Freehand recipe](https://github.com/apache/magpie/blob/main/tools/agent-guard/README.md#freehand).
Report whether the version the [staged engine](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md#freehand-without-a-snapshot)'s `current` names matches the installed tag, and that a newer tag is staged in the operator's own terminal with `stage-engine.sh freehand`; an engine `MAGPIE_AGENT_GUARD_SRC` names is reported as an override, not as drift.
Report drift and the refresh only; do not apply changes or require Claude configuration.
Then stop before the Claude-specific drift report below.

When the selected runtime is OpenHands, follow [docs/adapters/harnesses/openhands.md](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/openhands.md): compare the version of each installed Magpie family plugin with the release the adopter wants.
There is no guard hook, staged engine, or isolation profile for OpenHands, so report those as not available rather than as drift.
Report drift and the refresh only; do not apply changes or require Claude configuration.
Then stop before the Claude-specific drift report below.
