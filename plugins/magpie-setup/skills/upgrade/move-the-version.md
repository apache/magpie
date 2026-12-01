<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Moving the version

Read from [`SKILL.md` → Move the version](SKILL.md#move-the-version) when the version has to move.

It keeps its own rules: main checkout only, committed files staged only after showing them, never a commit.
This skill's [golden rules](SKILL.md#golden-rules) govern the plan below, not that flow.

Then:

- **Pinned snapshot**: once `setup update` finishes, continue with Gather in this run.
  If it stopped (a worktree, a moved tag, a refused fetch), stop here too and show its reason: checking against a snapshot still on the old version would check the wrong thing.
- **Marketplace**: on Claude Code, `/plugin marketplace update apache-magpie` moves the plugins
  (a plugin it leaves behind: `claude plugin update <plugin>@apache-magpie` in a terminal),
  and the updated plugins load only in a new session.
  Say so in one line, ask the user to restart the agent and run `/magpie-setup:upgrade` again, and stop; then phase 1 has nothing to do.
