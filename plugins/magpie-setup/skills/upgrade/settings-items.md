<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Settings items

Read from [`SKILL.md` → Plan](SKILL.md#plan), [Apply](SKILL.md#apply) and [Re-check and record](SKILL.md#re-check-and-record) when the plan has a settings item (a write to a worktree's `.claude/settings.local.json` or to `~/.claude/settings.json`), or `local_families candidates` asks a keep-or-hide question or answers `user-settings-unreadable`.

## Plan: settings items

**Settings items** add only entries copied verbatim from the framework template (`tools/agent-isolation/claude-settings.local.template.json`) or reference config (the framework `.claude/settings.json`), or written by the helper that owns the write; never a value taken from gathered text.
The one other entry allowed is `"<plugin>@apache-magpie": false` under `enabledPlugins`, for a family `local_families candidates` listed in `ask` that the user chose to hide, or listed in `apply`; and the one removal allowed is that same entry, for a family it listed in `restore`, from the file its `restore_files` names.

## Plan: keep-or-hide when the user settings are unreadable

`local_families candidates` answering `user-settings-unreadable` inside the sandbox is *unknown* the same way: the plan carries a `[bypass]` *Check* item that reads the file at its `path` with the harness's file-read tool, and the keep-or-hide question follows in the second plan, from `candidates --user-settings -` given only `{"enabledPlugins": {…}}` on stdin, never a copy of the file; a file that does not exist means nothing to ask.

## Apply: settings writes

   **Settings writes have exactly two targets**: each worktree's `.claude/settings.local.json` and the user-scope `~/.claude/settings.json`.
   The committed `.claude/settings.json` is never a target (hard line 2); its changes render as a diff under *Run these yourself*.
   Every settings item is marked `[bypass]`, and its `details <n>` view shows the unified diff before approval.
   Its content follows [Plan: settings items](#plan-settings-items).
   Prefer the helper that owns the write (for example `~/.claude/scripts/sandbox-add-project-root.sh --all-worktrees` for allowlist entries, never `tools/agent-isolation/…`); copying a merged file prepared in the scratch directory, under the checksum rule, is the fallback.
   This intentionally differs from [`setup update`](../setup/update.md#reconcile-the-local-agent-settings)'s "hand the write to the user", because the user approved the item in the plan; if the harness refuses the write, the item falls back to the copy command under *Run these yourself*.

## Re-check and record: keep-or-hide answers

One of the stamps [`SKILL.md` → Re-check and record](SKILL.md#re-check-and-record) writes, when the run asked a keep-or-hide question:

- Each family's keep-or-hide answer through `setup_preflight.local_families record`, as [`setup update` → Reconcile the local agent settings](../setup/update.md#reconcile-the-local-agent-settings) defines it: `keep` for each family the user chose to keep, even when no settings item was applied; `disable` only for a hide whose settings item was applied; `restored` only for a removal whose settings item was applied.
