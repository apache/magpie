<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [The staged guard engine on snapshot installs](#the-staged-guard-engine-on-snapshot-installs)
  - [When the hook blocks](#when-the-hook-blocks)
  - [Stage a version](#stage-a-version)
  - [After an update](#after-an-update)
  - [Linked worktrees](#linked-worktrees)
  - [The framework checkout](#the-framework-checkout)
  - [Kiro without a snapshot](#kiro-without-a-snapshot)
  - [Freehand without a snapshot](#freehand-without-a-snapshot)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# The staged guard engine on snapshot installs

On a pinned-snapshot install (`git-branch`, `git-tag` or `svn-zip`), the agent-guard hook of every harness
(Claude Code, Codex, Copilot CLI, Grok) loads its engine from a read-only copy in your home directory,
never from the project's `.apache-magpie/` snapshot:

```text
~/.local/share/apache-magpie/<harness>/agent-guard/<version>/
```

`<harness>` is `claude`, `codex`, `copilot`, `freehand`, `grok` or `kiro`.
The copy holds the engine and every plugin's skills (their guards, `SKILL.md` and other files) of `<version>`,
and a `STAGED` file recording the version, the source directory, its git commit and the time.

Which version the hook loads is decided in your home directory too:
`~/.local/share/apache-magpie/<harness>/agent-guard/current` names the version you staged last for that harness.
The hook loads that version, and only while the project's snapshot (`.apache-magpie/pyproject.toml`) is the same version;
any other snapshot version blocks until you stage it, even one whose older copy is still staged.
One version is current per harness, so projects pinned to different versions need restaging when you switch between them.

You stage the copy yourself, in your own terminal, from a fresh download of the version the project pins.
The agent cannot write there.
`setup install` and `setup update` print the exact command for your project; this page explains it.

Marketplace installs (the `magpie-agent-guard` plugin) load the engine from the plugin and need no staged copy.
The Codex and Copilot CLI hooks committed in the framework's own repository, and the Grok hook template for a framework checkout, load a staged copy too: see [The framework checkout](#the-framework-checkout).
Junie has its own staged copy, described in [the Junie adapter](../adapters/harnesses/junie.md#isolation).

## When the hook blocks

The hook fails closed.
Every shell command the agent runs is blocked when:

- the project has no `.apache-magpie/` snapshot (for example a fresh clone, before the snapshot is fetched), or
- the snapshot's version cannot be read, or
- that version is not the harness's `current` one, or its copy is not readable (for example after `setup update` moved it), or
- `magpie-python` is not installed, or the staged engine fails to start.

Each harness gets its own blocking answer:
Claude Code exit code 2, Codex and Copilot CLI a JSON `deny` decision, Grok a JSON `deny` decision with exit code 2.
The message names the version and the path it looked for.
Stage that version, then retry.

On a fresh clone whose committed Codex, Copilot or Grok hook is a snapshot registration,
fetch the snapshot ([other install methods](../quick-start/other-install-methods.md)) and stage its version in your own terminal before you start the agent.

The project root is the harness's project directory (`$CLAUDE_PROJECT_DIR`, `$GROK_WORKSPACE_ROOT`),
or for Codex and Copilot CLI the nearest directory at or above the working directory that holds `.apache-magpie/`,
so a `svn-zip` install that is not a git checkout works the same way.

## Stage a version

The command downloads the pinned version into a temporary directory and runs that copy's `tools/agent-guard/stage-engine.sh`.
The script copies the engine and every plugin's skills (their guards, `SKILL.md` and other files the engine reads), removes write permission, and moves the copy into place.
A copy of the same version that is already staged is replaced (so a branch or a dev version that moved is picked up), and `current` then names that version.
Name every harness you use on the project; each gets its own copy.

`<version>` is always the `version` in the snapshot's `pyproject.toml`, never the lock's `ref`: a tag such as `v1.0.0` is not a version.

For `git-branch` and `git-tag`, with `<url>` and `<ref>` from the project's committed `.apache-magpie.lock`:

```bash
t="$(mktemp -d)" && git clone --quiet --depth 1 --branch <ref> <url> "$t/magpie" \
  && sh "$t/magpie/tools/agent-guard/stage-engine.sh" --version <version> codex; rm -rf "$t"
```

For `git-tag`, also confirm the commit the lock records before staging:
add `&& test "$(git -C "$t/magpie" rev-parse HEAD)" = <commit>` after the clone.

For `svn-zip`, with `<version>` and `<sha512>` from the lock:

```bash
t="$(mktemp -d)" && cd "$t" \
  && curl -fsSLO https://dist.apache.org/repos/dist/release/magpie/<version>/apache-magpie-<version>-source.zip \
  && echo "<sha512>  apache-magpie-<version>-source.zip" | shasum -a 512 -c \
  && unzip -q apache-magpie-<version>-source.zip \
  && sh "apache-magpie-<version>/tools/agent-guard/stage-engine.sh" --version <version> codex; cd - >/dev/null; rm -rf "$t"
```

`--version` makes the script refuse a download whose version differs from the snapshot's.
On a `git-branch` pin, a branch that moved to a new version between the snapshot refresh and the staging is refused this way:
run `setup update` again.

## After an update

`setup update` fetches the new snapshot beside the old one (`.apache-magpie.next/`) and prints one command for you to run:
it stages the new version, from the ref the update fetched, and then swaps the snapshots, only if staging succeeded:

```bash
cd <project root> && rm -rf .apache-magpie.prev && { [ ! -e .apache-magpie ] || mv .apache-magpie .apache-magpie.prev; } && mv .apache-magpie.next .apache-magpie
```

The old snapshot stays in place until then; the swap also works when there is no old snapshot.
If `.apache-magpie/` is missing afterwards, the swap stopped half-way: run the same swap line again.

Earlier versions stay staged.
`setup-upgrade` and `setup-isolated-setup-update` list them; remove one with:

```bash
b=~/.local/share/apache-magpie/<harness>/agent-guard && chmod u+w "$b" && chmod -R u+w "$b/<old-version>" && rm -rf "$b/<old-version>"; chmod a-w "$b"
```

The staging script leaves each harness's `agent-guard` directory, its version directories and `current` read-only.

## Linked worktrees

Nothing is staged per worktree.
Each worktree's `.apache-magpie/` links to the main checkout's snapshot, so every worktree reads the same version and loads the same staged copy.

## The framework checkout

A clone of `apache/magpie` commits a guard hook for Codex (`.codex/config.toml`) and Copilot CLI (`.github/hooks/magpie.json`).
For Grok, install [`grok-agent-guard-hook.json`](../../plugins/magpie-setup/templates/grok-agent-guard-hook.json) as `.grok/hooks/magpie-agent-guard.json`, unless the `magpie-agent-guard` plugin is enabled.
Each loads the copy that `~/.local/share/apache-magpie/<harness>/agent-guard/current` names, whatever its version, never the checkout's own `tools/`.
A checkout has no snapshot version to match, so switching branches or pulling a new version keeps the hook working with the copy you staged last.

The hook answers every shell command with a JSON `deny` (for Grok with exit code 2) when `current` is missing or does not name a version, its copy is not staged, `magpie-python` is not installed, or the engine fails to run.
Only shell commands are blocked: the message says what to run, and you run it in your own terminal, not through the agent.

Before you start Codex, Copilot CLI or Grok with this hook in a clone of this repository, stage the engine once on each machine.
Name only the harnesses you use:

```bash
t="$(mktemp -d)" && git clone --quiet --depth 1 https://github.com/apache/magpie "$t/magpie" \
  && sh "$t/magpie/tools/agent-guard/stage-engine.sh" codex copilot grok; rm -rf "$t"
```

Then install the launcher if `~/.local/bin/magpie-python` is missing, from the root of the checkout:

```bash
uv python install 3.14
t=$(mktemp) && curl -fsSL https://raw.githubusercontent.com/apache/magpie/main/plugins/magpie-setup/launcher/magpie-python -o "$t" \
  && cmp "$t" plugins/magpie-setup/launcher/magpie-python && install -m 0755 "$t" ~/.local/bin/magpie-python
```

Codex runs a new or changed hook only after you trust it, so review it in `/hooks` as well.
A copy you already staged for a snapshot install of the same harness works here as it is.
The reverse needs care: staging from `main` moves `current`, so a project pinned to another version blocks until you [stage that version](#stage-a-version) again.

Run the staging command again to pick up guard and skill changes from `main`; nothing restages by itself.
Until you do, the hook applies the guards and the skills' `--caller` names of the staged copy.

To test a change to the engine itself, run its unit tests, or send an event to the checkout's engine directly:

```bash
echo '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"git status"}}' \
  | PYTHONPATH=tools/agent-guard/src magpie-python -m agent_guard --codex
```

To try it in a live session, review the change, then run `sh tools/agent-guard/stage-engine.sh codex` from your checkout in your own terminal, and stage from `main` again afterwards.

## Kiro without a snapshot

A Kiro Power or a skill imported on its own has no `.apache-magpie/` snapshot, so the Kiro guard hook
([template](../../plugins/magpie-setup/templates/kiro-agent-guard-hook.json)) has no snapshot version to match.
It loads the copy that `~/.local/share/apache-magpie/kiro/agent-guard/current` names, whatever its version,
and fails closed (exit code 2) when `current` is missing, does not name a version (the same `[0-9][0-9A-Za-z.+-]*` form a snapshot version takes, so it cannot lead outside the staged copies), or names a copy that is not staged.
The copy's `STAGED` file records where it came from.
`MAGPIE_AGENT_GUARD_SRC`, when set, overrides the staged copy: the hook then loads the engine from that `src` directory.

Stage the copy in your own terminal, from a clone of the release tag you installed
(`<version>` is the `version` in that tag's `pyproject.toml`):

```bash
t="$(mktemp -d)" && git clone --quiet --depth 1 --branch <tag> https://github.com/apache/magpie "$t/magpie" \
  && sh "$t/magpie/tools/agent-guard/stage-engine.sh" --version <version> kiro; rm -rf "$t"
```

Or use the SHA-512-verified release source archive, with the `svn-zip` command in [Stage a version](#stage-a-version) and `kiro` as the harness.
After an upgrade, stage the new tag the same way: `current` moves to it only once the new copy is in place.

## Freehand without a snapshot

Freehand reads its user-only `pre_bash` hook from `~/.freehand/config.json`, so it has no project snapshot from which to load the guard engine.
The [hook recipe](../../tools/agent-guard/README.md#freehand) loads the copy that `~/.local/share/apache-magpie/freehand/agent-guard/current` names and refuses every command when `current` is missing or invalid, its copy is not staged, `magpie-python` is unavailable, or the engine fails to run.
`MAGPIE_AGENT_GUARD_SRC`, when set, overrides the staged copy.

Stage the copy in your own terminal from a clone of the release tag you installed (`<version>` is the version in that tag's `pyproject.toml`):

```bash
t="$(mktemp -d)" && git clone --quiet --depth 1 --branch <tag> https://github.com/apache/magpie "$t/magpie" \
  && sh "$t/magpie/tools/agent-guard/stage-engine.sh" --version <version> freehand; rm -rf "$t"
```

Or use the SHA-512-verified release source archive, with the `svn-zip` command in [Stage a version](#stage-a-version) and `freehand` as the harness.
After an upgrade, stage the new tag the same way: `current` changes only after the new copy is in place.

The staged copy is protected only by being read-only.
An agent that can write to your home directory could still change it, so full protection against tampering needs the whole agent inside a sandbox ([`tools/agent-isolation`](../../tools/agent-isolation/), a container or a VM).
