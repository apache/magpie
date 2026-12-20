<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# The facts the sandbox hides: `host-probes`

Read before running the isolated-setup checker: from this skill's `SKILL.md` § *What to check* item 4, and from [`setup-isolated-setup-verify`](../isolated-setup-verify/SKILL.md) § *Run the checker first*.

Run this first, as a command of its own:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read host-probes
```

It runs outside the sandbox without a prompt and prints one JSON object of derived facts, never a file's content ([`host-probes`](../../../../tools/vetted-ops/README.md#what-the-sandbox-hides-host-probes)).
Save that object to `host-probes.json` in the scratch directory with the file-writing tool (the command line cannot carry a redirection) and pass it to the checker as `--host-probes`, which then decides checks 4 and 19b for the rc files and `~/.config/uv/uv.toml` the sandbox denies.

In this skill the same object answers two more items, so neither is a command for the user:

- Item 0's `agent-iso.sh` comparison: `agent_iso.state` is `same`, `differs`, `absent`, `no-source` (no plugin copy to compare with) or `unreadable`.
- Item 5, the comdev MCP checkouts: `comdev_mcp`, as [`comdev-mcp.md`](comdev-mcp.md#when-the-registration-cannot-be-read) reads it.

When `vetted-op-read` refuses `host-probes` as an unknown operation (an older vetted-ops), leave the option out and handle those items as the calling skill describes for a file the sandbox hides.
