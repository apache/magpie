<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# The vetted-ops split and exclusion — five drift checks

Read from `SKILL.md` § *The vetted-ops split and exclusion* when the adopter uses the `vetted-ops` dispatcher.

**First, and most important: has `vetted-op` drifted into `allow`?**
Only `vetted-op-read` belongs there by default.
The write dispatcher in an `allow` list grants the whole catalogue, because whoever runs an invocation chooses the caller name it passes.
Report that as a must-fix, ahead of anything else in this section.
`vetted-op-tracker` or `vetted-op-git` in `allow`, or an excluded write dispatcher with no matching `ask` rule, is the same must-fix.
`vetted-op-tracker`, `vetted-op-git` and `vetted-op` each in `ask` and in `sandbox.excludedCommands`, in the launcher form `~/.claude/magpie/vetted-ops/launcher/vetted-op <entry> *`, is the intended wiring; a missing entry is drift, since without the exclusion their writes fail in the sandbox (for `vetted-op-git`, an SSH push gets no connection through the sandbox's proxy and a linked worktree's administrative directory is read-only there).
`vetted-op-tracker-batch` and `vetted-op-tracker-batch-unprompted` are wired the same way.
A rule or exclusion still spelled `uv run --project ~/.claude/magpie/vetted-ops …` or `uvx --from ~/.claude/magpie/vetted-ops …` is drift too: those forms bypass the launcher's protected uv cache, so propose replacing each with its launcher entry.
`vetted-op-tracker-batch` in `allow` is the same must-fix as any write dispatcher there; `vetted-op-tracker-batch-unprompted` in `allow` is correct only when the approved policy sets `[approval] private_tracker_writes = "none"`, and a must-fix otherwise.
`vetted-op-label` is the exception: in `allow` (or `ask`) and in `sandbox.excludedCommands` is the intended wiring, since it runs only the four label writes and refuses every guarded label.
A missing pair is drift worth proposing (each label change otherwise prompts through `vetted-op`); excluded with neither rule is a must-fix.

For `vetted-op-cloud`, compare the exclusion, the approval rule, the credential denies and the
`cloud-cli` hook with [verification check 9](../isolated-setup-verify/conditional-checks.md#check-9--the-vetted-ops-split-and-exclusion).
Treat a missing protection as drift. Ask the maintainer to confirm any deliberate opt-in before preserving a cloud `allow`.

**Second, `permissions.deny` still covers both surfaces**, each with an `Edit` rule:

- `~/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/**`
- `~/.claude/magpie/**`
- `.apache-magpie-overrides/tools/vetted-ops/**`
- `//**/.apache-magpie-overrides/tools/vetted-ops/**` (the same path under any directory the write dispatchers could be run from)
- `~/.config/apache-magpie/vetted-ops/**` (the approved policies the dispatchers act on)
- `//**/.git/**/apache-magpie/tools/vetted-ops/**`, `//**/.svn/apache-magpie/tools/vetted-ops/**`, `//**/.apache-magpie-local/tools/vetted-ops/**` (a personal policy)

Report a missing rule as drift to repair, not a note.
A leftover `Write(…)` rule on either path is the opposite kind of drift: `Edit(path)` already binds every file-editing tool, and the file permission check does not match a `Write(path)` rule, so surface it as cruft to delete.
This check is the most likely to rot: the plugin-cache path carries the plugin *name*, so a family rename or a move of the dispatcher to another substrate plugin leaves a deny rule that looks plausible but matches nothing.
Resolve the glob against the installed tree and confirm it actually hits the catalogue, rather than eyeballing the string.

**Third, no `vetted-op` rule names the versioned plugin-cache path with a `*`.**
Rules and `sandbox.excludedCommands` entries spelled `~/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/*/tools/vetted-ops …` are the pre-fixed-path form.
The `*` also matches spaces, so it approves, and runs unsandboxed, a command with extra `uv` options spliced in where the version sits.
Report each one as a must-fix and propose the replacement, which names the fixed path the plugin's `SessionStart` hook maintains: `~/.claude/magpie/vetted-ops`.
Check the user-scope settings and any agent definition whose `tools:` list carries the rule, not only the project's `.claude/settings.json`.

**Fourth, read-only vetted ops never prompt.**
This is an imperative of the setup, so every gap is a must-fix, reported beside the first check rather than under "prompts you are paying".
Resolve `$HOME` and read every scope (user, project, project-local, managed where readable).
Report as a must-fix:

- a missing `vetted-op-read` allow rule, `Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)` with the literal `~`;
- an allowed form without its matching `sandbox.excludedCommands` entry, since such a call runs sandboxed and its `gh` fails silently;
- a leftover allow rule or exclusion spelled with the resolved `$HOME/.claude/magpie/vetted-ops` base, which the agent-guard `vetted-ops-spelling` guard now refuses anyway (propose removing it);
- any `permissions.ask` rule that matches a `vetted-op-read` launcher command, broad rules such as `Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op *)` included, since an ask rule prompts even when an allow rule matches;
- `permissions.blockReadsOutsideWorkingDirectories` on in any scope, under which every call prompts because the check cannot resolve the literal `~`;
- a missing vetted-ops `Edit` deny rule (the second check), since those rules are what make the unprompted read safe.

The reason is the background gatherer agents: they cannot surface a prompt, so each prompt is a silent denial and a bulk sync returns partial results.
This covers `vetted-op-read` only; `vetted-op-tracker`, `vetted-op-git` and `vetted-op` stay as the first check says.
The remedy is `setup-isolated-setup-install` Step V.1; shape and rationale: [`docs/setup/secure-agent-setup.md` → Read-only vetted ops never prompt](https://magpie.apache.org/docs/setup/secure-agent-setup/#read-only-vetted-ops-never-prompt).

**Fifth, the policy grants what the installed skills now use.**
A framework update adds vetted operations (the `git-*` publishing steps, `pr-add-label`), and a skill that uses one the policy does not grant falls back to commands the user pastes.
Run the caller-grant comparison of [`setup reconcile` check 3a](../setup/reconcile.md#the-sweep), with its label discovery for callers that label their pull requests, and report each missing grant or label as a proposal with its TOML diff.
The policy is `Edit`-denied to the agent.
Missing grants for callers the policy declares, in an approved policy whose installed vetted-ops has `vetted-op-grant`, are reported as the one `vetted-op-grant add <caller>:<op> …` command check 3a builds, with each grant's reason: it adds them and approves the result behind its own prompt, and [`setup-upgrade`](../upgrade/SKILL.md) offers it as a plan item.
For anything else the user applies the diff, then copies the policy into `~/.config/apache-magpie/vetted-ops/` again, since the approved copy is stale after any change.
