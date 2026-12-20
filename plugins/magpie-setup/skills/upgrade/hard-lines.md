<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Hard lines and *Run these yourself*

These lines stay exactly as the framework draws them, even when the user approves an item that would cross one.
A blocked item never runs; it is rendered under *Run these yourself* (a deny weakening under *Not offered*), in the plan preview and again in the summary, with a one-line reason.
A hard-line item is never under *Still open*.

## The four hard lines

### 1. Never write the vetted-ops policy

Covers `.apache-magpie-overrides/tools/vetted-ops/**` and the personal-layer copies.
It is a security control, and the sandbox profile denies the agent's writes to it.

**The one exception: the framework's own grants, added by `vetted-op-grant add`.**
Missing grants for callers the policy already declares (reconcile check 3a) are an **Add** plan item, not *Run these yourself*, when all of these hold:
`approval-status` reports the policy approved; `vetted-op-grant plan --json` runs (the installed vetted-ops has it) and lists them; and the harness runs `vetted-op-grant add` behind its own permission prompt (Claude Code with the `excludedCommands` and `ask` entries `sandbox-lint` expects, or Codex with its prompt rule).
The item runs that one command, never `[bypass]`: `add` is an excluded vetted operation, and its permission prompt, which the user answers, is the approval of the policy change; it refuses anything outside the installed framework example and writes the policy and its approved copy together.

```text
Add
  6. 2 grants the framework now gives declared callers → vetted-op-grant add (asks; adds and approves)
       pr-management-shepherd: + git-worktree-remove-batch  (vetted-op-git: from a change to an open pull request)
       pr-management-code-review: + pr-diff  (reads the change under review)
```

List each pair with the reason `plan` printed, under the item line.
Build the command from `plan`'s `missing` list after applying check 3a's conditions to each reason (a grant for another tracker backend is left out), as `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-grant add <caller>:<op> …`, one Bash call of its own.
Its re-check is `vetted-op-grant plan --json` again: the item is done when no applied pair is still missing and `approval-status` still reports `approved`.
When the policy is committed (`.apache-magpie-overrides/tools/vetted-ops/config.toml`), this is also the one exception to hard line 2:
`add` changes it in the working tree only, the item line ends `(committed policy: commit it yourself)`, and the agent never stages or commits it, so the change still lands through the project's review.

Everything else stays under *Run these yourself*, rendered as this section describes:
a caller the policy does not declare at all, a caller the example grants only in some policies (`conditional_callers`), any missing grant when the policy is not approved (verify check 11a; approve first, then the next run offers the item), and every missing grant when the installed vetted-ops has no `vetted-op-grant` or the harness cannot prompt for it.
Where `vetted-op-grant` is installed but the harness cannot run it, show the `add` command for the user's own terminal in place of the drafted policy.
This skill never marks a finding done on the user's word alone: the next run's Gather reports it again until a re-check finds it applied.

Render: the drafted policy written to the scratch directory, and the target path to save it to.
A caller grant finding (reconcile check 3a) left here adds only what the README example lists, as the minimal diff, also written to the scratch directory.

```text
• save <scratch>/vetted-ops-policy.toml as <target path>   (vetted-ops policy: the agent never writes it)
    adds git-fetch, git-worktree-add, … to "pr-management-shepherd"; diff: <scratch>/vetted-ops-policy.diff
```

When the policy is committed (`.apache-magpie-overrides/tools/vetted-ops/config.toml`), the change also lands through the project's review, as hard line 2 says.

**Re-approval.** The vetted-ops entry points, reads included, act only on a byte-for-byte copy in `~/.config/apache-magpie/vetted-ops/`, which the agent can neither read nor write.
When `vetted-op-read approval-status` reports `"approved": false`, or a grant change above was just drafted, render the user's copy command with the paths it printed, the policy path single-quoted:

```text
• review the policy's diff since your last approval first, then:
  mkdir -p ~/.config/apache-magpie/vetted-ops && cp '<policy>' ~/.config/apache-magpie/vetted-ops/<project>.toml   (stale approved copy: writes are refused until you re-approve)
```

Show instead the command `approval-status` reports in `approve_command` (`cd <checkout> && ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-approve`), which shows the user the diff and asks; the `cp` line above is the by-hand equivalent, never rendered with the placeholder ([the naming rule](../../../../tools/vetted-ops/README.md#configuration)).
When `approve_command` is `null` and `note` is set (a worktree whose policy differs from the main checkout's), show the note instead: there is nothing to approve here.
When `approve_command` is missing (a vetted-ops older than it), show the `cp` line and say the name is in the write refusal.
The main checkout is authoritative: from a worktree, the command approves the main checkout's policy, and a worktree whose policy differs stays refused until the change is in the main checkout.
A missing operator `[git]` table is not this skill's finding: `vetted-op-git` reports it in its own refusal.

### 2. Never edit a committed file

Covers `.claude/settings.json`, `.gitignore`, `.apache-magpie.lock` and `.apache-magpie-overrides/**`.
The one exception is a committed vetted-ops policy changed by `vetted-op-grant add`, as [hard line 1](#1-never-write-the-vetted-ops-policy) describes: in the working tree only, committed by the user.

Render: the unified diff written to the scratch directory, and the command to apply it.

```text
• git apply <scratch>/settings-json.diff   (committed file: review, apply and commit it yourself)
```

The per-machine `.claude/settings.local.json` (each worktree's) and the user-scope `~/.claude/settings.json` are not committed files: they can be plan items, marked `[bypass]` with their diff under `details <n>`, as [`SKILL.md` → Apply](SKILL.md#apply) describes.
Such an item adds only entries copied verbatim from the framework template or reference config, or written by the helper that owns the write.
If the harness refuses such a write, the item renders here as the copy command:

```text
• cp <scratch>/settings.local.json <worktree>/.claude/settings.local.json   (harness refused the approved settings write)
```

After an upgrade every skill raises `fingerprint-moved` until the `reconciled:` block in `.apache-magpie.lock` is refreshed.
The committed reconciliation stamp in `.apache-magpie.lock` is rendered as `/magpie-setup:setup reconcile`, which shows the stamp diff and stages it.
It never silences the findings with `acknowledged.skills`; that key keeps `setup config`'s narrower meaning.

### 3. Never weaken a deny rule or remove a sandbox restriction

Any settings scope.
Adding a missing deny, an allow-read for an already-intended path, or an exclusion the framework's reference config carries is allowed as a plan item; removing or loosening one is not.

Render: on a separate *Not offered* line, not under *Run these yourself*, with the reason and no command.

```text
Not offered
  • <rule> would be removed from <file>   (weakens a sandbox restriction)
```

### 4. Never read credential files

Covers `~/.config/uv/uv.toml`, `~/.config/apache-magpie/**`, `~/.ssh` private keys, `~/.config/gh`, and the rest of the `permissions.deny` `Read(...)` set.
A check that needs one is never a *Check* item, bypass or not.
A fact `vetted-op-read host-probes` reports (the `cache-dir` of `~/.config/uv/uv.toml`, the `agent-iso.sh` copy's digest) is taken from it instead: it reads the file outside the sandbox and prints only that fact, so the agent never reads the file.

Render: the command for the user's own terminal, and what its output should show.

```text
• gh auth status   (credential store: "Logged in to github.com" expected)
```

## Bypassed calls run only code the sandbox cannot write

Not a fifth hard line, but held as firmly: see [`SKILL.md` → Golden rules](SKILL.md#golden-rules).
A command that cannot meet it renders here:

```text
• re-run setup-isolated-setup-install Step L   (not a plain-content script copy: the container_gateway package)
```

## Always the user's commands

These are never run by the agent, whatever the plan says; each is printed with its reason:

- `git config --global …` changes.
- Anything needing `sudo`.
- Installing Python 3.14 or the `magpie-python` launcher (`uv python install 3.14`, `install -m 0755 … ~/.local/bin/magpie-python`): the sandbox may not write either place, and the launcher it installs is what every later hook runs.
- Anything needing a physical device, such as `ykman`.
- A claude-code upgrade: `npm install -g --no-save @anthropic-ai/claude-code@latest`.
- A plugin or marketplace update, a framework `git pull`, or a snapshot bump (`/magpie-setup:setup update`).
- Pinned-tool bumps (`bubblewrap`, `socat`): a manifest PR, never run here.
- On a harness with no sandbox bypass, every item that would carry `[bypass]`.
