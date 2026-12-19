<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Kiro CLI harness](#kiro-cli-harness)
  - [Harness contract](#harness-contract)
  - [Installing Magpie](#installing-magpie)
    - [Setup snapshot (recommended)](#setup-snapshot-recommended)
    - [Kiro Power](#kiro-power)
    - [One skill in Kiro IDE](#one-skill-in-kiro-ide)
  - [Deterministic guard rules](#deterministic-guard-rules)
  - [Spec-loop runner](#spec-loop-runner)
  - [Clean-environment wrapper](#clean-environment-wrapper)
  - [Upgrade Magpie](#upgrade-magpie)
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

Kiro has no `marketplace add`.
It gets Magpie through the setup snapshot, or as a [Kiro Power](https://kiro.dev/docs/powers/): Kiro's name for an Agent Plugins package, which Magpie's repository root is.
Either way, nothing about how Magpie behaves once it is there changes.

## Harness contract

| Magpie requirement | Kiro implementation |
|---|---|
| Skill discovery | Native, from `.kiro/skills/`, which the `kiro` row in [`agents.md`](../../../plugins/magpie-setup/skills/setup/agents.md) writes as a relay into the canonical `.agents/skills/` tree. Kiro CLI 3.7.1 or later also reads `.agents/skills/` directly, and the Kiro IDE can import one skill from a repository URL. |
| Deterministic guard | The `preToolUse` hook. Kiro pipes the event to the hook command and **blocks** the call when it exits `2`, returning stderr to the model — the Kiro equivalent of a Claude Code `PreToolUse` deny. |
| Spec-loop | The `kiro` profile passes the prompt positionally to `kiro-cli chat`, with `--no-interactive`. |
| Credential isolation | `kiro-iso` launches the CLI through the clean-environment wrapper. |

## Installing Magpie

There are three routes; the first works on every Kiro surface.

### Setup snapshot (recommended)

The [`setup`](../../../plugins/magpie-setup/skills/setup/SKILL.md) skill writes the pinned skills to `.agents/skills/`, which Kiro CLI 3.7.1 or later reads natively ([Kiro skills](https://kiro.dev/docs/skills/)).
The `.kiro/skills/` relay, which setup writes when `.kiro/` already exists or with `agents:kiro`, serves older CLIs and the Kiro IDE.
Upgrades go through `setup-upgrade` or `setup update`, as for every other snapshot harness.

### Kiro Power

Magpie's repository root is an Agent Plugins 1.0 package, which Kiro installs as a [Power](https://kiro.dev/docs/powers/).
Kiro copies the whole repository (about 89 MB, every skill family), not a single family plugin.

In the Kiro CLI, install from a fresh clone: Kiro copies the whole directory, and a working checkout can fail on untracked local files such as sockets.

```bash
git clone --depth 1 https://github.com/apache/magpie
kiro-cli powers install ./magpie
```

`kiro-cli powers uninstall magpie` removes it.
The CLI has no update command: pull or re-clone, then install again.

In the Kiro IDE, open the Powers panel, choose **Add Custom Power**, then **Import power from repository URL** (**Import power from GitHub** before IDE 1.4.236), enter `https://github.com/apache/magpie` and choose **Install** ([Kiro: installing powers](https://kiro.dev/docs/powers/installation/)).
A URL that names a tag or branch pins that version.
To update, open the power and choose **Check for updates**, then **Install updates**.

Magpie has verified only the CLI install, with Kiro CLI 3.12.1, which reports `Installed power "magpie"`.
Whether a session then activates Magpie's skills, and the IDE route, are not verified yet.
The manifest carries no hooks, so nothing runs when a power updates.

### One skill in Kiro IDE

Only the Kiro IDE imports a single skill from a URL: open **Agent Steering & Skills** in the Kiro panel, choose **+**, **Import skill**, then **Import skill from repository URL**.
The URL must name the skill's folder, not the repository root.
The `skills/<name>` entries are symlinks that GitHub's tree view does not open, so use the skill's real path on a release tag:

```text
https://github.com/apache/magpie/tree/<tag>/plugins/magpie-release-management/skills/vote-tally
```

The Kiro CLI has no URL import: copy the skill's folder into `.kiro/skills/` or `~/.kiro/skills/`.

## Deterministic guard rules

`PYTHONPATH=<src> magpie-python -m agent_guard --kiro` matches the shell tool, runs the shared `evaluate()`
core, and on a deny writes the reason to stderr and exits `2`. Register it in
the agent configuration's `hooks` field; the full recipe, including the event
shape Kiro sends, is in the
[agent-guard Kiro recipe](../../../tools/agent-guard/README.md#kiro-cli).

Because Kiro calls the same core as every other harness, the bundled and
skill-contributed guards, the `MAGPIE_*` overrides, and the deny reasons are
byte-for-byte identical to Claude Code's.

## Spec-loop runner

```bash
SPEC_LOOP_AGENT=kiro tools/spec-loop/loop.sh <spec>
```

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

The `kiro` name normalises to the `kiro-cli` binary. Like OpenCode and unlike
Claude Code, it takes no `--settings` filesystem grant or OS-level filesystem
isolation from Magpie. Its agent-guard hook still applies, but filesystem
isolation requires a sandbox the adopter runs around the whole agent.

## Upgrade Magpie

How Magpie moves to a new version depends on how it was installed:

- Setup snapshot: ask *"upgrade magpie"* to run [`setup-upgrade`](../../../plugins/magpie-setup/skills/upgrade/SKILL.md), or run `setup update`.
- Kiro Power in the CLI: pull or re-clone, then run `kiro-cli powers install` again; the CLI has no update command.
- Kiro Power in the IDE: **Check for updates**, then **Install updates**.
- One skill in the IDE: import it again from the new tag.

Every harness: [Upgrading Magpie](../../setup/marketplace.md#upgrading-magpie).

## Verify

```bash
uv run --directory tools/agent-guard --project . python -m pytest
bash tools/spec-loop/tests/test_runner_fixtures.sh
```

The guard tests cover the Kiro path end-to-end — the `--kiro` event parsing,
the exit-`2`-plus-stderr deny protocol, and that a decision from the shared
core survives unchanged. The runner fixtures verify the positional prompt and
the `--no-interactive` flag.

To verify in a live session, ask Kiro to run `git status --short`; it should
pass the guard. For a harmless denial probe, ask it to run
`git commit --dry-run --no-verify -m hook-probe` — the expected result is an
`agent-guard[no-verify]` denial before Git starts. The `--dry-run` flag
prevents the probe from creating a commit even if the hook is not registered.
