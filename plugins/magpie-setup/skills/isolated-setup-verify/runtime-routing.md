<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Runtime routing for a harness other than Claude Code

Read from `SKILL.md` § *Runtime routing* when the selected harness is not Claude Code.

A harness with no paragraph in this file is not routed yet: stop and report that, and do not continue with the Claude-specific procedure.

When the active harness is Codex, follow the full verification contract in [docs/adapters/harnesses/codex.md](https://magpie.apache.org/docs/adapters/harnesses/codex/#verify), including its hook-trust, vetted-operation and isolation-gap checks.
Report every Codex check and then stop.
Do not interpret the Claude settings checks below as Codex requirements.

When the selected runtime is Antigravity, follow
[docs/adapters/harnesses/antigravity.md](https://magpie.apache.org/docs/adapters/harnesses/antigravity/#verify): check the user-scope profile, guard registration, skill discovery, and actual runtime behavior.
Report static and live checks separately, including any checks not run and the documented isolation limits.
Do not require Claude configuration; then stop before the Claude-specific checks below.

When the selected runtime is Goose, follow
[docs/adapters/harnesses/goose.md](https://magpie.apache.org/docs/adapters/harnesses/goose/#verify): check that the plugin is installed for the user with its hook and sandbox runtime, that `agent-iso goose` launches it sandboxed in approve mode, and the actual runtime behavior of the guard, the deny rules and the sandbox.
Report static and live checks separately, including any checks not run and the documented limits.
Do not require Claude configuration; then stop before the Claude-specific checks below.

When the selected runtime is Junie CLI, follow [docs/adapters/harnesses/junie.md](https://magpie.apache.org/docs/adapters/harnesses/junie/#verify): check the user-scope hook registration and fail-closed options, the staged guard copy and its `denyWrite` protection, the global restricted sandbox policy, and the clean-environment launcher.
Run the documented live shell and native-path denial probes only through the active Junie CLI.
Report static checks separately from live guard, native-read, environment, filesystem and network results; mark MCP and IDE-plugin coverage unverified.
Do not require Claude configuration; then stop before the Claude-specific checks below.

When the selected runtime is Pi, follow
[docs/adapters/harnesses/pi.md](https://magpie.apache.org/docs/adapters/harnesses/pi/#verify): check that the framework package is installed for the user (not per project), that the Magpie extension loads, and the actual runtime behavior of the guard, the rules and the bash sandbox.
Report static and live checks separately, including any checks not run and the documented limits.
Do not require Claude configuration; then stop before the Claude-specific checks below.

When the selected runtime is Copilot CLI, follow [docs/adapters/harnesses/copilot.md](https://magpie.apache.org/docs/adapters/harnesses/copilot/#verify): check the hook registration and probe an allow, a deny and a silent write.

When the selected runtime is Grok, follow [docs/adapters/harnesses/grok.md](https://magpie.apache.org/docs/adapters/harnesses/grok/#verify): check with `grok inspect --json` that exactly one Magpie action-guard hook is active (the `magpie-agent-guard` plugin's, or the single project hook of a source or snapshot install), then probe one command Magpie permits and one known guard denial through the active Grok session.
Report static and live checks separately, including any checks not run and the documented limits: the guard inspects shell commands only and does not sandbox native file tools, MCP tools or the rest of the process ([trust and security boundary](https://magpie.apache.org/docs/adapters/harnesses/grok/#trust-and-security-boundary)).
Do not require Claude configuration; then stop before the Claude-specific checks below.

When the selected runtime is Kiro CLI, follow [docs/adapters/harnesses/kiro.md](https://magpie.apache.org/docs/adapters/harnesses/kiro/#verify): check that the guard hook is registered, that `magpie-python` is installed, that the hook has an engine (a [copy staged for Kiro](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md#kiro-without-a-snapshot) whose `current` names a staged version, or `MAGPIE_AGENT_GUARD_SRC` naming the engine's `src` directory where Kiro runs), and that the clean-environment wrapper provides `kiro-iso`.
Then probe one command Magpie permits (`git status --short`) and one known guard denial (`git commit --dry-run --no-verify -m hook-probe`, refused with `agent-guard[no-verify]`) through the active Kiro session.
Where a Kiro agent configuration exists, offer `sandbox-lint --kiro` and `permission-audit audit-kiro` on it.
Report static and live checks separately, including any checks not run and the documented limits: Magpie adds no OS-level sandbox, the guard inspects shell commands only, and a `.kiro/hooks` hook guards V3 sessions only, so a `--v2` run needs the agent-configuration form.
Do not require Claude configuration; then stop before the Claude-specific checks below.

When the selected runtime is OpenCode, follow [docs/adapters/harnesses/opencode.md](https://magpie.apache.org/docs/adapters/harnesses/opencode/#verify): check that `plugin.js` is a symlink, not a copy, from the framework checkout in exactly one of `.opencode/plugin/` and `~/.config/opencode/plugin/`, that `magpie-python` is installed, and that the clean-environment wrapper provides `opencode-iso`.
Then run the same allow and denial probes through the active OpenCode session.
Offer `sandbox-lint --opencode` and `permission-audit audit-opencode` on `opencode.json`.
Report static and live checks separately, including any checks not run and the documented limits: Magpie adds no OS-level sandbox, and the plugin inspects `bash` and `shell` commands only.
Do not require Claude configuration; then stop before the Claude-specific checks below.

When the selected runtime is Freehand, follow [docs/adapters/harnesses/freehand.md](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/freehand.md): check that the `pre_bash` hook is registered in `~/.freehand/config.json`, that `magpie-python` is installed, and that the guard engine is [staged for Freehand](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md#freehand-without-a-snapshot) under `~/.local/share/apache-magpie/freehand/agent-guard/` (or `MAGPIE_AGENT_GUARD_SRC` is set for framework development).
Magpie provides no OS-level sandbox or `freehand-iso` wrapper for Freehand, so report external container or VM isolation as a **manual check (not run)** (for example, confirming a denied read of `~/.freehand/auth.json` inside the adopter's container or VM) so a green report never implies untested isolation.
Report static and live checks separately, including any checks not run and the documented limit: Freehand has no built-in sandbox or approval prompt, so running it outside an adopter-supplied container or VM is unsupported.
Do not require Claude configuration; then stop before the Claude-specific checks below.

When the selected runtime is OpenHands, follow [docs/adapters/harnesses/openhands.md](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/openhands.md): ask the adopter to list the skills in a new conversation, and check that the expected Magpie skills appear under their short names, such as `triage`.
For the [action guard](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/openhands.md#action-guard), check that the `magpie-agent-guard` plugin is installed and its `hooks/hooks.json` has a `terminal` entry, and that `magpie-python` is installed wherever the agent runs; then probe one command Magpie permits, such as `git status`, and one known guard denial, such as `git commit --no-verify --dry-run`, through the active OpenHands session.
Report the guard as working only after both probes ran there; an installed plugin alone is not proof.
Magpie provides no OS-level sandbox for OpenHands, and `agent-iso` is untested with it, so report container isolation and the confirm-every-action policy as **manual checks (not run)** so a green report never implies untested isolation.
Report static and live checks separately, including any checks not run and the documented limits: the guard checks `terminal` commands only, and a local OpenHands backend is not a sandbox.
Do not require Claude configuration; then stop before the Claude-specific checks below.
