<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# User-scope scripts with a sync repo

Read from [`SKILL.md` → Up-front confirmations](SKILL.md#up-front-confirmations) when the user maintains a `~/.claude-config` sync repo.

   If yes, the skill installs user-scope scripts as **symlinks**
   into `~/.claude-config/scripts/` rather than `cp`-ing into
   `~/.claude/scripts/` — the symlink approach is what makes
   sync push the upgrades to other machines automatically.
   **Except `container-gateway-hook.sh`**, which is always a plain
   copy owned by the user: the managed-settings dispatcher that runs
   it refuses a symlink, whose target could be swapped after the
   checks. A symlink already in its place is replaced by a copy
   (`rm` the link first — a `cp` onto it would write through it into
   the sync repo), and `setup-isolated-setup-update` reports the copy
   when it drifts from the framework's.
