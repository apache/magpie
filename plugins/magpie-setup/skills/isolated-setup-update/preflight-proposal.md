<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# When the pre-flight proposes this skill

Read from [`SKILL.md` → When the pre-flight proposes this skill](SKILL.md#when-the-pre-flight-proposes-this-skill) when the user asks why the pre-flight proposed this skill, or how to change its interval, silence it, or run it on demand.

Every skill's pre-flight proposes this one when the isolated setup is used on this machine, for one of two reasons:

- **An upgrade changed the secure-setup files.**
  The checker fingerprints the files an install copies or mirrors (`tools/agent-isolation/`, `tools/agent-guard/src/`, `tools/container-gateway/src/`, the dogfooded `.claude/settings.json`; documentation excluded).
  When that fingerprint differs from the one recorded by this skill's last run, it proposes a run, once per change.
- **The interval has elapsed.**
  Weekly by default, counted from the last run or the last time it was suggested.
  Set `isolated_setup_update_interval_days` in `project.md` in the personal layer or in `.apache-magpie-overrides/project.md` (project-wide); `0` turns the timer off and keeps the change report.

"Used on this machine" means this skill or `setup-isolated-setup-install` has recorded a run here, or the project's `.claude/settings*.json` enables the sandbox.
To silence both reasons, set `"isolated_setup": {"enabled": false}` in the `reconciled.json` of the `stamp_dir` that `setup_preflight.layers` prints (in a linked worktree, its own; `"enabled": true` there undoes an opt-out it inherits from the main checkout).
The proposal never runs this skill by itself.
To run it on demand, invoke it directly: `/magpie-setup:isolated-setup-update` on a Claude Code marketplace install, `/magpie-setup-isolated-setup-update` on a pinned snapshot or self-adoption, and `$magpie-setup-isolated-setup-update` on Codex.
