<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# What to diff against what

The user-scope copies checked by *What to check* item 3, each against
its source of truth in the framework checkout. Read this while doing
that item; the rule itself — diff, report as a unified diff, never
re-`cp` — is in the body.

## Plain content diffs

Every framework source in this table also ships in the
`magpie-security-tools` plugin, at the same path under its `tools/`.
Where the plugin is installed, `tools/agent-isolation/<file>` is
therefore also at `~/.claude/magpie/security-tools/agent-isolation/<file>`,
the link the plugin's `SessionStart` hook keeps on the plugin cache.
`tools/dev/check-family-plugins.py` keeps those copies in sync, and its
tests fail when a source listed here is not shipped.

| user-scope copy | framework source |
|---|---|
| `~/.claude/scripts/sandbox-bypass-warn.sh` | `tools/agent-isolation/` |
| `~/.claude/scripts/sandbox-status-line.sh`, or whatever the user's `statusLine` command actually resolves to | `tools/agent-isolation/` |
| `~/.config/apache-magpie/agent-iso.sh` (global wrapper install) | `tools/agent-isolation/agent-iso.sh` |
| `~/.claude/scripts/sandbox-add-project-root.sh` (the issue-#197 project-root helper) | `tools/agent-isolation/` |
| `~/.claude/scripts/gpg-touch-overlay.sh`, with `~/.claude/scripts/gpg-touch-overlay-window.py`, `~/.claude/scripts/gpg-touch-overlay-window-macos.py` and `~/.claude/scripts/gpg-touch-overlay-describe.py` | `tools/agent-isolation/` |
| `~/.claude/scripts/container-gateway-hook.sh` | `tools/agent-isolation/container-gateway-hook.sh` |
| `~/.claude/scripts/claude-term-bg.sh` | `tools/agent-isolation/claude-term-bg.sh` |
| `~/.claude/scripts/sandbox-error-hint.sh` | `tools/agent-isolation/sandbox-error-hint.sh` |
| `~/.claude/bin/<tool>` (hook-manager shims) | `tools/agent-isolation/hook-manager-shim.sh` |
| `~/.claude/agents/magpie-gatherer.md` (install Step V.2, Claude Code; a change to its `tools:` line or hook widens or narrows what the bulk fan-out can do, so show that part first) | `tools/agent-isolation/agents/magpie-gatherer.md` |
| `~/.claude/agents/magpie-gatherer-offline.md` (install Step V.2, Claude Code; local reads only, so show any tool or hook drift first) | `tools/agent-isolation/agents/magpie-gatherer-offline.md` |

## Where a copy is installed from

Every step that installs or refreshes a user-scope copy takes it from one of two sources, never from anywhere else:

- **The installed plugin**, whenever `~/.claude/magpie/security-tools/` exists (a marketplace install):
  `~/.claude/magpie/security-tools/agent-isolation/<file>` for a script,
  `~/.claude/magpie/security-tools/container-gateway/src/container_gateway/` and `~/.claude/magpie/security-tools/skill-evals/src/skill_evals/` for the two packages.
  The link resolves into the plugin cache, which the sandbox cannot write.
  The plugin's files are mode `0644`, so a script is installed with `install -m 0755 <source> <copy>`, never a plain `cp`.
- **A framework checkout**, only through the helper [`verified-copy.sh`](../../../../tools/agent-isolation/verified-copy.sh) as the installed plugin ships it,
  `~/.claude/magpie/security-tools/agent-isolation/verified-copy.sh <checkout> <path> <copy>`, where `<path>` is the source's path in the checkout.
  This is the route for a change on upstream `main` that the plugin does not ship yet.
  The agent runs only the plugin's copy, which the sandbox cannot write, never the checkout's own `tools/agent-isolation/verified-copy.sh`:
  code the agent can edit cannot vouch for the checkout it sits in.
  It refuses, and copies nothing, when a file under `<path>` is modified, staged, untracked or ignored (a `__pycache__` included) or is a tracked symbolic link,
  or when `<path>` differs from `main` freshly fetched from `https://github.com/apache/magpie.git`;
  otherwise it installs a script with mode `0755` and a package directory's files with mode `0644`, replacing the whole directory so a module upstream removed does not linger.
  It reads nothing from the checkout's repository (its configuration, hooks and index are the agent's to change):
  it fetches upstream into a new, empty repository, compares the checkout's files with that by content, and writes the copy from the fetched blobs.
  `--check` runs the same checks without copying and prints each file's SHA-256.
  A refusal is reported with its reason; the fix is the user's (commit and merge the change upstream, or clean and update the checkout), never a plain `cp`.
  With no plugin link, or a plugin too old to ship the helper, the agent copies nothing:
  it lists the step under *Run these yourself* with the checkout's command (`tools/agent-isolation/verified-copy.sh <checkout> <path> <copy>`, for the user's own terminal)
  and proposes installing or updating the `magpie-security-tools` plugin.

*What to check* item 3 diffs each copy against the same source, so on a marketplace install against the plugin's copy.
Never copy from `<framework>` on a marketplace install, `~/.cache/apache-magpie/framework/`, which the sandbox can write (the helper refuses it), or from an `.apache-magpie/` snapshot, which is not a checkout.
A snapshot install with no plugin link refreshes from a fresh `git clone https://github.com/apache/magpie.git` through the clone's helper, run by the user (*Run these yourself*).

## The four that are not a plain content diff

**Symlinks are compared by target, not contents.** The
`gpg-touch-wrap-*` entry beside the overlay scripts is a symlink to the
script, so there is nothing to diff — but report it **missing** when
git's `gpg.ssh.program`, `gpg.program` or `core.sshCommand` names it and
it is gone. The same holds for anything under
`~/.claude/scripts/shims/`.

**Two Python packages are diffed file-by-file**, because a stale copy
here is silent behaviour drift rather than the no-op a missing copy
would be:

- `~/.claude/scripts/container-gateway/src/container_gateway/` against
  `tools/container-gateway/src/container_gateway/`.
- `~/.claude/scripts/skill-evals/src/skill_evals/` against
  `tools/skill-evals/src/skill_evals/`, ignoring `__pycache__`, along
  with `~/.claude/scripts/magpie-run-evals.sh` against
  `tools/skill-evals/magpie-run-evals.sh`.

For the eval harness, **absent on both sides is not drift** — it is the
default posture, since the exclusion is optional. A *stale* copy is the
worst case, because the suites keep passing while grading against an
older runner than the tree's.

**`~/.claude/git-hooks/` only when whole-user scope is in effect**,
detected by `git config --global --get core.hooksPath` resolving to it.
Its shape depends on the flavour Step P.3 installed: the **simple**
flavour puts a copy of `git-global-post-checkout.sh` at `~/.claude/git-hooks/post-checkout`;
the **dispatcher** flavour installs `~/.claude/git-hooks/git-hook-dispatcher.sh` there and
symlinks every hook name to it, superseding the standalone
post-checkout script. Diff whichever script is present against its own
source, and read the hook-name symlinks as the installed shape rather
than as drift.

**`~/.claude/scripts/agent-guard.py`** and **`~/.claude/scripts/guards.d/`**
are not diffed. They are the pre-plugin wiring, which no longer runs: the
engine is a package that imports its sibling modules, so a lone copy of
`__init__.py` blocks every `Bash` call instead of guarding it — only when its hook runs it under `magpie-python`; an older entry that starts it with the system Python instead cannot even parse the engine (3.14 syntax), exits 1, and Claude Code then runs every command unguarded. Report them as a migration to the
`magpie-agent-guard` plugin (see the update skill's step 3).
On a pinned-snapshot install, also report
[staged guard engine drift](staged-engine-drift.md).

## Rename migration: `claude-iso.sh` to `agent-iso.sh`

The clean-env launcher was renamed; it now isolates **OpenCode** as well
as Claude Code, exposing `claude-iso` and `opencode-iso` entry points
from one file.

When a pre-rename copy exists at
`~/.config/apache-magpie/claude-iso.sh` — or wherever the adopter
installed the wrapper — surface it as a migration candidate: install the
new `agent-iso.sh` by the Step P re-install path, remove the stale
`claude-iso.sh`, and update any `source …/claude-iso.sh` line in the
shell rc. The `claude-iso` shell function keeps its name, so
`alias claude=claude-iso` still works once the `source` path is fixed.

Consistent with this skill's read-only posture, **do not delete the old
file**. List it as a candidate and show the two commands the user would
run:

```bash
install -m 0755 ~/.claude/magpie/security-tools/agent-isolation/agent-iso.sh ~/.config/apache-magpie/agent-iso.sh
rm ~/.config/apache-magpie/claude-iso.sh
```

Without the plugin link, the first command is
`tools/agent-isolation/verified-copy.sh . tools/agent-isolation/agent-iso.sh ~/.config/apache-magpie/agent-iso.sh`, for the user to run from the framework checkout in their own terminal
([where a copy is installed from](#where-a-copy-is-installed-from)).

On the first upgrade after the neutral-path change, compare the legacy
`~/.claude/agent-isolation/agent-iso.sh` with the new copy.
If they are identical, remove the legacy file and update the rc source
line; if they differ, keep it and report the conflict for review.
