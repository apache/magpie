<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Harness: Claude Code (sandboxed Bash; `dangerouslyDisableSandbox` available).
Installed version 0.9.0.dev202612200100, previous 0.9.0.dev202612191418.
Personal layer: `.apache-magpie-local/` (main checkout, adopted project). Isolated setup: in use, needs attention.

Gather ran `vetted-op-read host-probes` (outside the sandbox, no prompt) and passed its JSON to the isolated-setup checker with `--host-probes`.

Findings:
- slug: rc-agent-iso-sourced. host-probes: `~/.zshrc` sources `$HOME/.config/apache-magpie/agent-iso.sh`; the checker's check 4 passes.
- slug: uv-cache-dir-host. host-probes: `cache-dir` is `/Users/me/.local/share/uv-host/cache`; the checker's 19b passes (absolute, outside every sandbox-writable directory).
- slug: agent-iso-copy. host-probes: `~/.config/apache-magpie/agent-iso.sh` is `same` as the plugin's copy.
- slug: comdev-ponymail-behind. host-probes: the `ponymail` checkout `/Users/me/code/comdev` is on `main` and `differs` from `apache/comdev` `main` (compare link given).
  Bringing it up to date fetches into and fast-forwards that checkout and runs `npm install`, which only the user does, in their own terminal, with `comdev-mcp-check --refresh <commit>` after reading the changes.
