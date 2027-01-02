<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [OpenCode harness](#opencode-harness)
  - [Harness contract](#harness-contract)
  - [Deterministic guard rules](#deterministic-guard-rules)
  - [Spec-loop runner](#spec-loop-runner)
  - [Clean-environment wrapper](#clean-environment-wrapper)
  - [Upgrade Magpie](#upgrade-magpie)
  - [Validation](#validation)
  - [Verify](#verify)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# OpenCode harness

**Capability:** capability:platform

**Harness:** OpenCode

OpenCode uses Magpie's skill sources, deterministic action guard, spec-loop
runner, and clean-environment wrapper. Nothing about a Magpie skill or a guard
rule is harness-aware: the same files that serve Claude Code serve OpenCode,
through a different registration mechanism.

## Harness contract

| Magpie requirement | OpenCode implementation |
|---|---|
| Skill discovery | OpenCode is part of the cluster that converged on `.agents/skills/`, which is the canonical target the `universal` row in [`agents.md`](../../../plugins/magpie-setup/skills/setup/agents.md) already writes. It also reads `.opencode/skills/` and `.claude/skills/` in the project, and `~/.config/opencode/skills/`, `~/.claude/skills/` and `~/.agents/skills/` for the user. OpenCode has no plugin marketplace (`opencode plugin <module>` installs npm modules only, and Magpie is not on npm), so a personal install links skill directories from a framework checkout into `~/.agents/skills/`. |
| Tool bridges | Skills invoke the existing `tools/*` CLI adapters through OpenCode's shell tool (`bash`, or `shell` in V2); authenticated forge, tracker, workflow, and publication actions use the [vetted-operations contract](vetted-operations.md). |
| Deterministic guard | A [plugin](https://opencode.ai/docs/build/plugins/) supporting OpenCode V1 (`tool.execute.before`) and V2 (`ctx.tool.hook("execute.before", ...)`) forwards each `bash`/`shell` command to `PYTHONPATH=<framework>/tools/agent-guard/src magpie-python -m agent_guard --opencode` and throws the deny reason, which aborts the tool call. |
| Spec-loop | The `opencode` profile passes the prompt positionally to `opencode run`, with `--auto`, `--model`, and `--format json`. |
| Credential isolation | `opencode-iso` launches the CLI through the clean-environment wrapper. |

## Deterministic guard rules

OpenCode aborts a tool call whose before-execute hook throws, which
is the OpenCode equivalent of a Claude Code `PreToolUse` deny. The plugin in
[`tools/agent-guard/opencode/plugin.js`](../../../tools/agent-guard/opencode/plugin.js)
exports a V2 default definition (`setup(ctx)` registering
`ctx.tool.hook("execute.before", ...)`) and a V1 `server()` compatibility
entrypoint (`tool.execute.before`), plus the named `AgentGuardPlugin` export
for older V1 loaders, so one symlinked file works with OpenCode 1.18.29+ and
V2. It forwards each `bash` (V1) or `shell` (V2) command to the shared
`evaluate()` core and throws with the reason the core returns. In V2, the
guard resolves the session's directory from `event.sessionID` and resolves
the call's `workdir` against it when present.
A session OpenCode cannot find falls back to the plugin's location,
and a command that is not a string blocks the call.
The shared guard helper starts the launcher in that resolved directory when it is a directory,
so the OpenCode server process's own working directory does not affect the launcher's start-directory check.

Register it by symlinking the plugin from the framework checkout into
OpenCode's plugin directory. Do not copy it:

```bash
# For this project:
mkdir -p .opencode/plugin
ln -s "<framework>/tools/agent-guard/opencode/plugin.js" .opencode/plugin/agent-guard.js
# Or, for every project (not both, or the guard runs twice):
mkdir -p ~/.config/opencode/plugin
ln -s "<framework>/tools/agent-guard/opencode/plugin.js" ~/.config/opencode/plugin/agent-guard.js
```

Install `magpie-python` first, as described in [Prerequisites](../../../tools/agent-guard/README.md#prerequisites).
Without it, every guarded call is blocked and the error gives the two install commands.
The symlink must point to the file in the framework checkout: the plugin resolves
its shared launcher helper and `tools/agent-guard/src` relative to that real path.
A copied plugin blocks every non-empty `bash` or `shell` call and explains that
it must be symlinked.

The plugin runs
`PYTHONPATH=<framework>/tools/agent-guard/src magpie-python -m agent_guard --opencode`.
Exit `2` blocks with stdout as the reason, or stderr when stdout is empty.
A launcher failure, exit `126` or `127`, timeout, or signal also blocks;
an error inside the engine itself fails open as documented in
[`docs/security/threat-model.md` C-E5](../../security/threat-model.md#111-claimed-properties)
and [D4](../../security/threat-model.md#112-disclaimed-properties).

Because the harnesses call the same `evaluate()`, the bundled and
skill-contributed guards, the `MAGPIE_*` overrides, and the deny reasons are
byte-for-byte identical. Full wiring notes are in the
[agent-guard OpenCode recipe](../../../tools/agent-guard/README.md#opencode).

## Spec-loop runner

The `opencode` profile in [`tools/spec-loop/lib.sh`](../../../tools/spec-loop/lib.sh)
runs `opencode run --auto --model … "<prompt>"` from the repository root and
asks for stream JSON with `--format json`. Setting `SPEC_LOOP_AGENT=opencode`
is normally the whole configuration:

```bash
SPEC_LOOP_AGENT=opencode SPEC_LOOP_MODEL=anthropic/claude-sonnet-5-5 \
  tools/spec-loop/loop.sh <spec>
```

OpenCode is the one harness whose reasoning-effort band is not an identity
mapping: the runner translates the neutral `low` / `medium` / `high` to
`--variant minimal` / `medium` / `max`. See the
[spec-loop guide](../../../tools/spec-loop/README.md).

## Clean-environment wrapper

```bash
source ~/.config/apache-magpie/agent-iso.sh  # the global install, never a checkout or cache: secure-agent-setup.md → The clean-env wrapper
opencode-iso
```

`opencode-iso` applies the same `env -i` credential strip as `claude-iso`, and
adds no settings grant or OS-level filesystem isolation from Magpie. OpenCode's
`permission` policy and agent-guard hook still apply, but filesystem isolation
requires a sandbox the adopter runs around the whole agent. Network restrictions
and tool approval are separate controls, described in the
[secure-agent setup](../../setup/secure-agent-setup.md).

## Upgrade Magpie

Ask *"upgrade magpie"* or invoke `magpie-setup-upgrade`.
On the pinned snapshot it runs `setup update` first, then checks and fixes this machine and project.
Every skill stops on a snapshot behind the committed lock and proposes it.
A personal install linked from a framework checkout upgrades with `git pull` in that checkout; then run the skill for the check-and-fix phase.
Every harness: [Upgrading Magpie](../../setup/marketplace.md#upgrading-magpie).

## Validation

A macOS 27.2.1 probe on 2026-12-11 with OpenCode v2.5.0 and its local
`deepseek-v4.1-flash` model ran the `optimize-agents-md` suite through the
skill-evals runner with an empty working directory and exact comparison:
6 of 7 cases passed.
`step-diagnose/case-1-oversized-task-sections` timed out at 180 s and again at
360 s, so the gap is long-prompt latency, not a wrong answer.
The `agents-md` suite passed 13 of 23 in exact mode; the ten failures all added
a `reason` key that the exact comparator rejects, so they need the prose grader
to judge and are not a content result.

A second probe on 2026-12-18 with OpenCode v2.6.1 on macOS 26.6.2 and the
`opencode-go/deepseek-v4.1-flash` model ran the two live guard probes from
[Verify](#verify) in a temporary Git repository, with the plugin symlinked at
`.opencode/plugin/agent-guard.js` and the checkout's `magpie-python` launcher
on `PATH`: `git status --short` ran and printed the untracked directory, and
`git commit --dry-run --no-verify -m hook-probe` was blocked before Git
started with `agent-guard[no-verify]` and the prek-hook reason.
This exercises the V2 `setup(ctx)` entrypoint and the OpenCode V2 `shell`
tool; it does not cover a full secure setup or sandboxed skill runs.

This does not establish full parity: Linux, the desktop app and IDE, the
secure setup's verify and doctor flows and sandboxed skill runs, and the
non-exact grader remain unverified.

## Verify

```bash
uv run --directory tools/agent-guard --project . python -m pytest
node --test tools/agent-isolation/pi/guard.test.ts
bash tools/spec-loop/tests/test_runner_fixtures.sh
```

The Python guard tests cover the `--opencode` transport. The Node suite, also
wrapped by `tools/agent-isolation/tests/test_pi_policy.py`, exercises the
plugin's V1 and V2 entrypoints, command routing, symlink-only loading,
throw-on-deny contract, and preservation of the shared core's decision. The
runner fixtures verify the positional prompt, the `--auto` flag, and the effort-band translation,
including the `low` → `minimal` mapping that is unique to this harness.

To verify in a live session, start OpenCode from the checkout root and ask it
to run `git status --short`; it should pass the guard. For a harmless denial
probe, ask it to run `git commit --dry-run --no-verify -m hook-probe` — the
expected result is an `agent-guard[no-verify]` denial before Git starts. The
`--dry-run` flag prevents the probe from creating a commit even if the plugin
is not registered.
