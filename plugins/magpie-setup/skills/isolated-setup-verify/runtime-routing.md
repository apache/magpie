<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Runtime routing for isolated setup verification

Use only the section named by `guide`.
Only the Claude Code section continues to the Claude Code checklist in `SKILL.md`.
For every other target stop before that branch, even if Claude Code is running.
Report static and live checks separately, including skipped checks and documented limits.
When `live_checks` is false, inspect files only and leave session probes unverified.
Skip commands that install, format or rewrite files, including `prek run doctoc --all-files`.
Mark framework-only checks unavailable in an adopter checkout as unverified.

## claude

Only this branch requires Claude settings files.
For a matching session, run the Claude Code [checklist](SKILL.md#the-checks), including the checker.
When `live_checks` is false, skip the checker and all probes.
In that case apply the file-only parts of the checklist, including [manual](manual-checks.md) and [conditional](conditional-checks.md) checks.

## codex

Follow [the Codex verification procedure](https://magpie.apache.org/docs/adapters/harnesses/codex/#verify).
Check hook trust, vetted rules and credential read isolation independently.
If the guard is missing or untrusted, ask the operator to review `/hooks`.
If vetted operations are enabled, verify [both launchers](https://magpie.apache.org/docs/adapters/harnesses/codex/#vetted-operations) allow `vetted-op-read` and prompt for `vetted-op` and `vetted-op-tracker`.
Recommend replacing a write allowance with `prompt` only if observed.

## antigravity

Follow [docs/adapters/harnesses/antigravity.md](https://magpie.apache.org/docs/adapters/harnesses/antigravity/#verify): check the user-scope profile, guard registration, skill discovery, and actual runtime behavior.

## goose

Follow [docs/adapters/harnesses/goose.md](https://magpie.apache.org/docs/adapters/harnesses/goose/#verify): check that the plugin is installed for the user with its hook and sandbox runtime, that `agent-iso goose` launches it sandboxed in approve mode, and the actual runtime behavior of the guard, the deny rules and the sandbox.

## junie

Follow [docs/adapters/harnesses/junie.md](https://magpie.apache.org/docs/adapters/harnesses/junie/#verify): check the user-scope hook registration and fail-closed options, the staged guard copy and its `denyWrite` protection, the global restricted sandbox policy, and the clean-environment launcher.
Run the documented live shell and native-path denial probes only through the active Junie CLI.
Report static checks separately from live guard, native-read, environment, filesystem and network results; mark MCP and IDE-plugin coverage unverified.

## pi

Follow [docs/adapters/harnesses/pi.md](https://magpie.apache.org/docs/adapters/harnesses/pi/#verify): check that the framework package is installed for the user (not per project), that the Magpie extension loads, and the actual runtime behavior of the guard, the rules and the bash sandbox.

## copilot

Follow [docs/adapters/harnesses/copilot.md](https://magpie.apache.org/docs/adapters/harnesses/copilot/#verify): check the hook registration and probe an allow, a deny and a silent write.

## grok

Follow [docs/adapters/harnesses/grok.md](https://magpie.apache.org/docs/adapters/harnesses/grok/#verify): check with `grok inspect --json` that exactly one Magpie action-guard hook is active (the `magpie-agent-guard` plugin's, or the single project hook of a source or snapshot install), then probe one command Magpie permits and one known guard denial through the active Grok session.
The guard inspects shell commands only and does not sandbox native file tools, MCP tools or the rest of the process ([trust and security boundary](https://magpie.apache.org/docs/adapters/harnesses/grok/#trust-and-security-boundary)).
