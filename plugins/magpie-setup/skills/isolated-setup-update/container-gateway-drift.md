<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Container-gateway hook drift

Read from [`SKILL.md` → What to check](SKILL.md#what-to-check), check 4, when any settings scope registers a hook that runs `container-gateway-hook.sh`, or the managed-settings dispatcher is installed.

   - **A container-gateway hook registered for another machine.**
     The `SessionStart` / `SessionEnd` / `PreToolUse` hooks run `container-gateway-hook.sh` by its absolute path, which differs between macOS (`/Users/<you>`) and Linux (`/home/<you>`).
     Report a registered path that does not exist on this machine as a **must-fix** (the gateway never starts), one registered only in `~/.claude/settings.local.json` as a **must-fix** too (Claude Code does not load that file, so the hook never runs), and one in a `~/.claude/settings.json` that links into a synced config repo as drift; the remedy is the setup guide's [Fixing your other machines](https://magpie.apache.org/docs/setup/secure-agent-setup/#container-gateway): move the entries into each machine's managed-settings drop-in `managed-settings.d/50-magpie-container-gateway.json`, which runs the root-owned dispatcher `<managed-settings dir>/magpie/container-gateway-dispatch`. Report a `~/.claude/scripts/container-gateway-hook.sh` that is a symlink while the dispatcher is registered as a **must-fix** (the dispatcher refuses links, so the gateway never starts; the remedy is a plain copy, `rm` the link first). Report an installed dispatcher that differs from `tools/agent-isolation/container-gateway-dispatch.sh` as drift (re-run the guide's `install` line), and one that is not root-owned, or is writable by anyone but root, as a **must-fix**.
   - **No on-demand container-gateway hook.**
     A machine wired with only the `SessionStart` / `SessionEnd` pair has no `PreToolUse` `Bash` hook running `container-gateway-hook.sh ensure`, so a gateway that exits mid-session (idle timeout, another session on the project ending, a crash) stays down until the next session.
     Report it as drift when the start/stop pair is registered, and propose the `PreToolUse` entry from the setup guide's [Container gateway](https://magpie.apache.org/docs/setup/secure-agent-setup/#container-gateway) section, by the same absolute path as the pair.
   - **A `SessionEnd` gateway hook with no `timeout`.**
     Without a per-hook `timeout` (5 seconds or more) every `SessionEnd` hook on the machine shares Claude Code's 1.5 s default budget, which the gateway's `stop` can use up on its own, so other hooks are cancelled on exit.
     Report it as drift and propose `"timeout": 10` on that hook: for the managed drop-in, the guide's [Fixing your other machines](https://magpie.apache.org/docs/setup/secure-agent-setup/#container-gateway) `jq … | sudo tee` lines, printed for the user to run.
