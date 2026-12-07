<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [The staged guard engine on snapshot installs](#the-staged-guard-engine-on-snapshot-installs)
  - [When the hook blocks](#when-the-hook-blocks)
  - [Stage a version](#stage-a-version)
  - [After an update](#after-an-update)
  - [Linked worktrees](#linked-worktrees)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# The staged guard engine on snapshot installs

On a pinned-snapshot install (`git-branch`, `git-tag` or `svn-zip`), the agent-guard hook of every harness
(Claude Code, Codex, Copilot CLI, Grok) loads its engine from a read-only copy in your home directory,
never from the project's `.apache-magpie/` snapshot:

```text
~/.local/share/apache-magpie/<harness>/agent-guard/<version>/
```

`<harness>` is `claude`, `codex`, `copilot` or `grok`.
`<version>` is the framework version of the project's snapshot, read from `.apache-magpie/pyproject.toml`.
The copy holds the engine and every plugin's skills (their guards, `SKILL.md` and other files) of that version.

You stage the copy yourself, in your own terminal, from a fresh download of the version the project pins.
The agent cannot write there.
`setup install` and `setup update` print the exact command for your project; this page explains it.

Marketplace installs (the `magpie-agent-guard` plugin) and the framework's own checkout are unchanged:
they keep loading the engine from the plugin and from the checkout's `tools/`.
Junie has its own staged copy, described in [the Junie adapter](../adapters/harnesses/junie.md#isolation).

## When the hook blocks

The hook fails closed.
Every shell command the agent runs is blocked when:

- the project has no `.apache-magpie/` snapshot (for example a fresh clone, before the snapshot is fetched), or
- the snapshot's version cannot be read, or
- no readable copy is staged for this harness and that version (for example after `setup update` moved it), or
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
A version that is already staged is left unchanged.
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

`setup update` fetches the new snapshot beside the old one (`.apache-magpie.next/`), prints the staging command for the new version,
and swaps the two in one command only once you have staged it.
The old snapshot stays in place until then, so the hook keeps resolving a version throughout the update.

Earlier versions stay staged.
`setup-upgrade` and `setup-isolated-setup-update` list them; remove one with:

```bash
chmod -R u+w ~/.local/share/apache-magpie/<harness>/agent-guard/<old-version> && rm -rf ~/.local/share/apache-magpie/<harness>/agent-guard/<old-version>
```

## Linked worktrees

Nothing is staged per worktree.
Each worktree's `.apache-magpie/` links to the main checkout's snapshot, so every worktree reads the same version and loads the same staged copy.
