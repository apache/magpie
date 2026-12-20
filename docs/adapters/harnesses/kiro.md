<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Kiro CLI harness](#kiro-cli-harness)
  - [Harness contract](#harness-contract)
  - [Installing skills](#installing-skills)
  - [Deterministic guard rules](#deterministic-guard-rules)
  - [Spec-loop runner](#spec-loop-runner)
  - [Clean-environment wrapper](#clean-environment-wrapper)
  - [Upgrade Magpie](#upgrade-magpie)
  - [Validation](#validation)
  - [Verify](#verify)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Kiro CLI harness

**Capability:** capability:platform

**Harness:** Kiro CLI

Kiro uses Magpie's skill sources, deterministic action guard, spec-loop runner,
and clean-environment wrapper. As everywhere else, nothing about a Magpie skill
or a guard rule is Kiro-aware: the same files serve it through a different
registration mechanism.

Kiro is the one supported harness with **no marketplace**. It installs skills
per-skill from a GitHub subdirectory rather than consuming a repository root,
which changes how Magpie arrives and nothing about how it behaves once there.

## Harness contract

| Magpie requirement | Kiro implementation |
|---|---|
| Skill discovery | Native. Setup writes the `.kiro/skills/` relay (the `kiro` row in [`agents.md`](../../../plugins/magpie-setup/skills/setup/agents.md)) into the canonical `.agents/skills/` tree only when `.kiro/` already exists or with `agents:kiro` ("Active-target selection": any other registry target already present in the repo is added to the active set, and `agents:<list>` is an explicit opt-in). Kiro 3.7.1+ also reads `.agents/skills/` directly. Kiro also installs a skill directly from a GitHub subdirectory on a pinned tag. |
| Tool bridges | Skills invoke the existing `tools/*` CLI adapters through Kiro's shell tool (`execute_bash`); authenticated forge, tracker, workflow, and publication actions use the [vetted-operations contract](vetted-operations.md). |
| Deterministic guard | The V3 `PreToolUse` hook in `.kiro/hooks/` on the `shell` matcher (every built-in shell tool), from the [template](../../../plugins/magpie-setup/templates/kiro-agent-guard-hook.json). Kiro pipes the event to the hook command and **blocks** the call when it exits `2`, returning stderr to the model — the Kiro equivalent of a Claude Code `PreToolUse` deny. |
| Spec-loop | The `kiro` profile passes the prompt positionally to `kiro-cli chat --v3 --no-interactive --trust-all-tools`. |
| Credential isolation | `kiro-iso` launches the CLI through the clean-environment wrapper, and sourcing the wrapper aliases `kiro-cli` to it. |

## Installing skills

There is no marketplace to add. Point Kiro's *install from GitHub* at the
subdirectory of the skill you want, on a pinned tag:

```text
https://github.com/apache/magpie/tree/<tag>/plugins/magpie-release-management/skills/vote-tally
```

`<tag>` is a Magpie release tag.
The path is the skill's own directory under its family plugin, because the `skills/<name>` entries are symlinks, which GitHub's tree view does not open.

Kiro reads the `SKILL.md` there. Pin a tag rather than tracking
`main`: without a marketplace there is no update command to run later, so the
version you install is the version you keep until you install again.

That per-skill shape is why Kiro is absent from the family-plugin story. A
family plugin is a bundle, and Kiro does not consume bundles — you take the
skills you want, one at a time.

## Deterministic guard rules

`PYTHONPATH=<src> magpie-python -m agent_guard --kiro` matches the shell tool, runs the shared `evaluate()`
core, and on a deny writes the reason to stderr and exits `2`.
Register it by copying the [hook template](../../../plugins/magpie-setup/templates/kiro-agent-guard-hook.json)
to `.kiro/hooks/magpie-agent-guard.json`; the full recipe, including the event
shape Kiro sends, is in the
[agent-guard Kiro recipe](../../../tools/agent-guard/README.md#kiro-cli).
A `.kiro/hooks` guard protects V3 sessions only: a `--v2` run needs the agent-configuration form described in the same recipe.

Because Kiro calls the same core as every other harness, the bundled and
skill-contributed guards, the `MAGPIE_*` overrides, and the deny reasons are
byte-for-byte identical to Claude Code's.

## Spec-loop runner

```bash
SPEC_LOOP_AGENT=kiro-cli tools/spec-loop/loop.sh <spec>
```

The runner launches `kiro-cli chat --v3 --no-interactive --trust-all-tools`.
`--v3` because a headless run without a harness flag runs V2, where the `.kiro/hooks` guard does not apply.
`--trust-all-tools` because headless Kiro refuses every tool call without it, like the bypass flag the other harnesses get; the Magpie guard hook still runs on V3 with it.

Two Kiro-specific details the runner handles: the model is selected through the
agent configuration under `.kiro/agents` rather than a `--model` flag, and the
output is plain text only — there is no structured mode to ask for. Its
reasoning-effort scale runs to `xhigh` and `max`; the runner maps the neutral
`low`/`medium`/`high` band onto `--effort`.

## Clean-environment wrapper

```bash
source ~/.config/apache-magpie/agent-iso.sh  # the global install, never a checkout or cache: secure-agent-setup.md → The clean-env wrapper
kiro-iso
```

The `kiro` name normalises to the `kiro-cli` binary, and sourcing the wrapper
aliases `kiro-cli` (the binary you type) to `kiro-iso`, not `kiro`, which is Kiro's IDE launcher.
To keep `kiro-cli` unwrapped, put `kiro-cli` or `kiro` in `AGENT_ISO_EXCLUDE`, or set `AGENT_ISO_DISABLE_KIRO=1`; `kiro-iso` stays available.
The wrapper also keeps `MAGPIE_AGENT_GUARD_SRC` when it is set in your shell, for Kiro only: it is a path, not a credential, and without it the guard hook blocks every shell call.
Like OpenCode and unlike
Claude Code, it takes no `--settings` filesystem grant or OS-level filesystem
isolation from Magpie. Its agent-guard hook still applies, but filesystem
isolation requires a sandbox the adopter runs around the whole agent.

## Upgrade Magpie

Kiro has no update command: install each skill again from the new tag.
If you installed `setup-upgrade` (`plugins/magpie-setup/skills/upgrade`), ask *"upgrade magpie"* afterwards for the check-and-fix phase.
Nothing prompts you.
Every harness: [Upgrading Magpie](../../setup/marketplace.md#upgrading-magpie).

## Validation

Kiro CLI 3.12.1 on macOS, 2026-12-18.
Kiro 3.x has two harnesses: interactive `kiro-cli` runs V3 by default, and a headless run with no harness flag runs V2 unless `--trust-all-tools` is passed.

- **Guard:** the V3 hook from the template and the V2 agent-configuration recipe each deny `git commit --dry-run --no-verify` with the `agent-guard[no-verify]` reason and allow `git status --short`, also with `--trust-all-tools`.
  On first V3 launch Kiro rewrites a V2 agent file to its own format and keeps a `.bak`.
  A `.kiro/hooks` guard did not fire in a `--v2` headless run.
- **`kiro-iso`:** login survives the clean environment (`kiro-iso whoami`).
  With the guard hook installed and `MAGPIE_AGENT_GUARD_SRC` stripped, every shell call is blocked; with it kept, the guard allows `git status` and denies `--no-verify`.
- **Skill discovery:** with the `.agents/skills/` and `.kiro/skills/` relays in place, Kiro lists `vote-tally` by its frontmatter name.
- **Spec-loop:** a headless run without `--trust-all-tools` refuses every tool call ("tool permission approval is not supported in non-interactive mode"), which is why the profile passes it.
- **Skill evals:** `--cli "kiro-cli chat --v3 --no-interactive"` on the `local-smoke` cases of `ci-runner-audit` passed 4 of 4, as did `--cli "claude -p"`.

Not checked: Linux, Windows, the Kiro IDE, and a full spec-loop run.

## Verify

```bash
uv run --directory tools/agent-guard --project . python -m pytest
bash tools/spec-loop/tests/test_runner_fixtures.sh
```

The guard tests cover the Kiro path end-to-end — the `--kiro` event parsing,
the exit-`2`-plus-stderr deny protocol, and that a decision from the shared
core survives unchanged. The runner fixtures verify the positional prompt and
the `--v3`, `--no-interactive` and `--trust-all-tools` flags.

To verify in a live V3 session with `.kiro/hooks/magpie-agent-guard.json` in place (and `MAGPIE_AGENT_GUARD_SRC` set; under `kiro-iso` the wrapper keeps it), ask Kiro to run `git status --short`; it should
pass the guard. For a harmless denial probe, ask it to run
`git commit --dry-run --no-verify -m hook-probe` — the expected result is an
`agent-guard[no-verify]` denial before Git starts. The `--dry-run` flag
prevents the probe from creating a commit even if the hook is not registered.
