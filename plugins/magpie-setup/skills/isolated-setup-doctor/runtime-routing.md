<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Runtime routing for a harness other than Claude Code

Read from `SKILL.md` § *Runtime routing* when the selected harness is not Claude Code.

A harness with no paragraph in this file is not routed yet: stop and report that, and do not continue with the Claude-specific procedure.

When the active harness is Codex, first require the static verification in [docs/adapters/harnesses/codex.md](https://magpie.apache.org/docs/adapters/harnesses/codex/#verify), then run the shared live environment probes inside the active Codex sandbox.
Attribute failures separately to native sandbox/network denial, approval policy, or the POSIX agent-iso layer.
Do not prescribe a `.claude` settings change for a Codex failure.
Then stop before the Claude-specific branch below.

When the selected runtime is Antigravity, follow
[docs/adapters/harnesses/antigravity.md](https://magpie.apache.org/docs/adapters/harnesses/antigravity/#doctor): verify the user-scope profile first, then diagnose the actual tool result in the active Antigravity session.
Distinguish sandbox limits, permission-rule denials, guard-hook failures, and wrapper or authentication problems.
Do not require Claude configuration or prescribe Claude settings changes; then stop before the Claude-specific probes below.

When the selected runtime is Goose, follow
[docs/adapters/harnesses/goose.md](https://magpie.apache.org/docs/adapters/harnesses/goose/#doctor): verify the plugin, its sandbox runtime and the launcher first, then diagnose the actual tool result in the active Goose session.
Distinguish sandbox limits or a missing sandbox runtime, hook denials (deny rules or the guard), a hook that failed closed, approve-mode declines, and wrapper or provider-key problems.
Do not require Claude configuration or prescribe Claude settings changes; then stop before the Claude-specific probes below.

When the selected runtime is Junie CLI, follow [docs/adapters/harnesses/junie.md](https://magpie.apache.org/docs/adapters/harnesses/junie/#verify) for static hook, staged-guard, sandbox-policy and launcher checks before diagnosing a live failure.
Distinguish a missing or non-fail-closed hook, shell-guard denial, sensitive native-path denial, environment stripping, sandbox filesystem/network behavior, and provider or wrapper failures.
Do not infer native-read, MCP, hook-process or IDE-plugin isolation from a passing CLI command; mark untested behavior unverified.
Do not require Claude configuration or prescribe Claude settings changes; then stop before the Claude-specific probes below.

When the selected runtime is Pi, follow
[docs/adapters/harnesses/pi.md](https://magpie.apache.org/docs/adapters/harnesses/pi/#doctor): verify the package install first, then diagnose the actual tool result in the active Pi session.
Distinguish sandbox limits or a sandbox that could not start, permission-rule denials, guard denials, and wrapper or authentication problems.
Do not require Claude configuration or prescribe Claude settings changes; then stop before the Claude-specific probes below.

When the selected runtime is Copilot CLI, follow [docs/adapters/harnesses/copilot.md](https://magpie.apache.org/docs/adapters/harnesses/copilot/#doctor): verify the hook first, then diagnose the actual tool result in the live session.

When the selected runtime is Grok, follow [docs/adapters/harnesses/grok.md](https://magpie.apache.org/docs/adapters/harnesses/grok/#verify) for the static check first: `grok inspect --json` should show exactly one active Magpie action-guard hook. Then diagnose the actual tool result in the active Grok session.
Distinguish guard denials (an `agent-guard[...]` reason), a hook process that failed closed (exit 2, as a missing Python hook target gives), Grok permission rules or prompts, a project hook Grok has not been trusted to run, and provider or login problems.
Do not infer native-file, MCP or process isolation from the guard: it inspects shell commands only.
Do not require Claude configuration or prescribe Claude settings changes; then stop before the numbered probes below, which test Claude Code's sandbox.

When the selected runtime is Kiro CLI, follow [docs/adapters/harnesses/kiro.md](https://magpie.apache.org/docs/adapters/harnesses/kiro/#verify) for the static hook and wrapper checks first, then diagnose the actual tool result in the active Kiro session.
Distinguish guard denials (an `agent-guard[...]` reason), a hook that blocked because the launcher is missing, no engine is [staged for Kiro](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md#kiro-without-a-snapshot) (or its `current` does not name a staged version) and `MAGPIE_AGENT_GUARD_SRC` is unset, or `MAGPIE_AGENT_GUARD_SRC` does not name the engine, Kiro's own permission prompts and tool rules, and wrapper or login problems.
Do not infer native-tool or MCP isolation from the guard: it inspects shell commands only.
A `.kiro/hooks` hook guards V3 sessions only, so a `--v2` run needs the agent-configuration form: tell a `--v2` run the guard never saw apart from a guard that failed.
Do not require Claude configuration or prescribe Claude settings changes; then stop before the numbered probes below, which test Claude Code's sandbox.

When the selected runtime is OpenCode, follow [docs/adapters/harnesses/opencode.md](https://magpie.apache.org/docs/adapters/harnesses/opencode/#verify) for the static plugin and wrapper checks first, then diagnose the actual tool result in the active OpenCode session.
Distinguish guard denials, a plugin that blocks every call because it was copied instead of symlinked or because `magpie-python` is missing, OpenCode `permission` rules, and wrapper or provider problems.
Do not infer native-tool or MCP isolation from the plugin: it inspects `bash` and `shell` commands only.
Do not require Claude configuration or prescribe Claude settings changes; then stop before the numbered probes below, which test Claude Code's sandbox.

When the selected runtime is Freehand, follow [docs/adapters/harnesses/freehand.md](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/freehand.md) for the static `pre_bash` hook, staged-engine, and `magpie-python` checks first, then diagnose the actual tool result in the active Freehand session.
Distinguish guard denials (an `agent-guard[...]` reason), a hook that failed closed because `magpie-python` is missing or the engine is not [staged for Freehand](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md#freehand-without-a-snapshot), denials from the adopter-supplied container or VM, and provider or credential (`~/.freehand/auth.json`) problems.
Do not infer sandboxing from the `pre_bash` hook alone: Magpie adds no OS-level sandbox or `freehand-iso` wrapper for Freehand, and Freehand has no built-in sandbox or approval prompt, so external isolation is mandatory.
Do not require Claude configuration or prescribe Claude settings changes; then stop before the numbered probes below, which test Claude Code's sandbox.

When the selected runtime is OpenHands, follow [docs/adapters/harnesses/openhands.md](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/openhands.md), then diagnose the actual tool result in the active OpenHands session.
Distinguish missing skills, guard denials (an `agent-guard[...]` reason), a guard hook that failed closed because `magpie-python` is missing or the engine failed (`agent-guard: blocked`), denials from OpenHands' own confirmation policy, denials from the adopter-supplied container, and provider or credential problems.
When skills are missing, check whether they were expected from `.agents/skills/`: OpenHands skips every Magpie skill there because the directory name differs from the skill's `name`, so the fix is to load the [family plugins](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/openhands.md#family-plugins-load).
When the guard does not fire, check that the installed `magpie-agent-guard` plugin has the [`terminal` hook entry](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/openhands.md#action-guard), which older releases lack.
Do not infer sandboxing from a local backend, which has none.
Do not require Claude configuration or prescribe Claude settings changes; then stop before the numbered probes below, which test Claude Code's sandbox.
