<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [comdev-mcp-check](#comdev-mcp-check)
  - [Prerequisites](#prerequisites)
  - [Running it](#running-it)
  - [What it trusts](#what-it-trusts)
  - [Tests](#tests)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# comdev-mcp-check

**Capability:** substrate:setup

**Harness:** agnostic

Reports, and on request fast-forwards, the local `apache/comdev` checkouts the `ponymail` and `apache-projects` MCP servers run from.
Those servers track `main` rather than a pinned release
([`tools/ponymail/tool.md` → Keeping the checkout current](../ponymail/tool.md#keeping-the-checkout-current)),
so the check is how an operator learns that theirs has fallen behind.

It reads where the servers are registered from `~/.claude.json`, which the agent's sandbox cannot read,
so **the operator runs it in their own terminal**, never the agent.
[`isolated-setup-update` check 5](https://github.com/apache/magpie/blob/main/plugins/magpie-setup/skills/isolated-setup-update/comdev-mcp.md) prints the command.

## Prerequisites

- **Runtime:** Python 3.14 through `uv` (`uvx --from …` or `uv run --project …`); standard library only.
- **CLIs:** `git`, and `npm` for a `--refresh` run.
- **Credentials / auth:** none; `apache/comdev` is public. It reads `~/.claude.json`, so it runs in the operator's own terminal, never from a sandboxed agent, which cannot read that file.
- **Network:** `github.com`, for the `git fetch` of `apache/comdev` `main`, and the npm registry for `npm install`.

## Running it

From an installed plugin (the `SessionStart` hook links `~/.claude/magpie/security-tools` to it):

```bash
UV_CACHE_DIR="$HOME/.local/share/apache-magpie/comdev-mcp-check/uv-cache" uvx --from ~/.claude/magpie/security-tools/comdev-mcp-check comdev-mcp-check
```

Without that plugin, from your own checkout of the framework:

```bash
UV_CACHE_DIR="$HOME/.local/share/apache-magpie/comdev-mcp-check/uv-cache" uv run --project <checkout>/tools/comdev-mcp-check comdev-mcp-check
```

`<checkout>` is a clone of the framework that no agent session can write, never `<framework>`:
sandboxed commands can write that copy, and this command runs outside the sandbox.

Without arguments it only reports: one line per registered server,
how many commits its checkout is behind `apache/comdev` `main`,
the commit on `main` it compared with, and a compare link.
Read the changes, then run it again with that commit:

```bash
UV_CACHE_DIR="$HOME/.local/share/apache-magpie/comdev-mcp-check/uv-cache" uvx --from ~/.claude/magpie/security-tools/comdev-mcp-check comdev-mcp-check --refresh <the commit after 'main at'>
```

That run fetches again but fast-forwards to the commit reviewed, never past it,
then runs `npm install` in each server's own directory.
Restart the agent afterwards so the servers reload.

## What it trusts

- Only `~/.claude.json`, user-scope and per-project registrations alike, and only an absolute `…/index.js` path in a server's `args`.
  Never a `.mcp.json`, which a cloned repository or a sandboxed agent can write.
- Only an `origin` that is exactly `apache/comdev` on GitHub, as `git remote get-url --all` reports it after any `insteadOf` rewrite, and only a checkout on `main`.
  A checkout failing either, or whose fetch fails, is reported and skipped.
- `git fetch` and `git merge` run with `core.hooksPath=/dev/null`, so no hook in the checkout runs.
  Beyond that it trusts the checkout's own `.git/config`, as any git command run there does: the checkout is the operator's.
- A refresh checks every checkout before changing any,
  and changes nothing in one where the commit is not on the `main` just fetched, where the checkout is already past it,
  or where the working tree has local changes, which `npm install` would otherwise run.
  Two servers sharing a checkout end on the same commit, even when the first install rewrites a lockfile.
  A run after a failed install retries it; if that install left the lockfile modified, the run names the local changes,
  and `git -C <checkout> checkout -- .` clears them.

Standard library only; it needs `git`, and `npm` for a refresh.

## Tests

```bash
uv run --project tools/comdev-mcp-check pytest tools/comdev-mcp-check/tests
```

They run the command against fake registrations and a real git checkout, with a `git` wrapper that sends only `fetch` to a local upstream.
