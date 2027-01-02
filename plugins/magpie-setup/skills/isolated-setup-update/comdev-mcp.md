<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Check 5 — comdev MCP checkouts (`ponymail`, `apache-projects`)

Read from `SKILL.md` § *What to check* when either server is registered in the user or project `mcpServers` config.

   These ASF MCP servers are installed from a local `apache/comdev` checkout and are **tracked at `main`, not pinned**.
   Unlike the system tools in check 2, there is no cooldown and no manifest bump, because comdev ships them as in-repo source with no tagged releases (see [`tools/ponymail/tool.md` → Keeping the checkout current](../../../../tools/ponymail/tool.md#keeping-the-checkout-current)).
   For each server registered in the user/project `mcpServers` config, take two paths from the `index.js` in its `args`:
   - `<server-dir>` is the directory that holds that `index.js`, such as `/home/me/code/comdev/mcp/ponymail-mcp`.
     It is **not** `mcp/<server name>`: the directories are `mcp/ponymail-mcp` and `mcp/apache-projects-mcp`, while the registered names are `ponymail` and `apache-projects`.
   - `<root>` is the checkout root, `git -C <server-dir> rev-parse --show-toplevel`.

   Every command you print carries those resolved absolute paths, never a placeholder: the operator pastes it into a shell as it stands.
   Then:
   - Confirm `origin` is an `apache/comdev` URL and the checkout is on `main` (`git -C <root> rev-parse --abbrev-ref HEAD`).
     Flag a detached HEAD / feature branch as drift; remediation `git -C <root> checkout main`.
   - Run `git -C <root> fetch origin main` (the live fetch the read-only verify skill defers to update) and report the behind-count (`git -C <root> rev-list --count HEAD..origin/main`).
     When behind, print — do not run — the refresh commands, one `npm install` per registered server:

     ```bash
     git -C <root> pull --ff-only
     ( cd <server-dir> && npm install )
     ```

   Surface the upstream compare link (`https://github.com/apache/comdev/compare/<local-sha>...main`) so the operator can see what changed before pulling.
   Do not pull or `npm install` for them — the fast-forward stays an explicit, user-run step, same as the framework-checkout pull in check 1.

## When the registration cannot be read

Under the secure setup the sandbox denies `~/.claude.json`, where Claude Code keeps `mcpServers`, so the agent may not learn either path.
Do not hand the operator a command with a placeholder in it.

Read the `comdev_mcp` part of `vetted-op-read host-probes` first ([`host-probes`](../../../../tools/vetted-ops/README.md#what-the-sandbox-hides-host-probes)): it reads the registration outside the sandbox, without a prompt, and reports each server's checkout as `current`, `differs` (with the compare link), `not-on-main`, `foreign-origin`, `not-a-checkout` or `unknown`.
It compares with `git ls-remote` and never fetches, so it changes nothing; every path it prints is resolved, so a remediation line carries it as it stands.
Only for a checkout that `differs`, or when an older vetted-ops refuses `host-probes`, hand the operator [`comdev-mcp-check`](../../../../tools/comdev-mcp-check/README.md), to run in their own terminal, not through the agent:

```bash
UV_CACHE_DIR="$HOME/.local/share/apache-magpie/comdev-mcp-check/uv-cache" uvx --from ~/.claude/magpie/security-tools/comdev-mcp-check comdev-mcp-check
```

Without the `magpie-security-tools` plugin, the operator runs the same tool from their own checkout of the framework, which no agent session can write, never `<framework>`: sandboxed commands can write that copy, and this command runs outside the sandbox.
The command is then `UV_CACHE_DIR="$HOME/.local/share/apache-magpie/comdev-mcp-check/uv-cache" uv run --project <checkout>/tools/comdev-mcp-check comdev-mcp-check`; ask the operator for the absolute path of `<checkout>` before handing it over.
It reads the registration from `~/.claude.json` only, user-scope and per-project registrations alike, and only an absolute `index.js` path in them: never a `.mcp.json`, which a cloned repository or a sandboxed agent can write.
It makes the same checks as the steps above: an origin that is exactly `apache/comdev` on GitHub, as `git remote get-url` reports it after any `insteadOf` rewrite; the `main` branch; a fetch that succeeded.
A checkout failing one of them is reported and skipped, never counted.
Its `git fetch` and `git merge` run with `core.hooksPath=/dev/null`, so no hook in the checkout runs.

Without arguments it only reports: one line per registered server, with the commit on `apache/comdev` `main` it was compared with and a compare link.
When a checkout is behind, the operator reads the changes, then runs it again with `--refresh <the commit it printed after 'main at'>`.
That run fetches again but fast-forwards to the commit the operator reviewed, never past it.
It checks every checkout before changing any, and changes nothing in one where that commit is not on the `main` just fetched, where the checkout is already past it, or where the working tree has local changes, which `npm install` would otherwise run.
It then runs `npm install` in every checked server's own directory, so two servers sharing a checkout end on the same commit, even when the first install rewrites a lockfile.
A run after a failed install retries it; if that install left the lockfile modified, the run names the local changes, and `git -C <checkout> checkout -- .` clears them.
Restart the agent afterwards so the servers reload.

## After the report

The follow-up [`SKILL.md` → After the report](SKILL.md#after-the-report) names for a comdev checkout:

- comdev MCP checkout behind `origin/main` → run the printed `git pull --ff-only` + `npm install`; no manifest bump or cooldown (these track `main` by design).
  If the checkout is on the wrong branch or installed from a non-`apache/comdev` remote, re-install per [`tools/ponymail/tool.md`](../../../../tools/ponymail/tool.md#keeping-the-checkout-current) / [`tools/apache-projects/tool.md`](../../../../tools/apache-projects/tool.md#keeping-the-checkout-current).
