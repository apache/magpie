<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Settings items

Read from [`SKILL.md` → Plan](SKILL.md#plan), [Apply](SKILL.md#apply) and [Re-check and record](record-and-summary.md#re-check-and-record) when the plan has a settings item (a write to a worktree's `.claude/settings.local.json` or to `~/.claude/settings.json`), or `local_families candidates` asks a keep-or-hide question or answers `user-settings-unreadable`.

## Plan: settings items

**Settings items** add only entries copied verbatim from the framework template (`tools/agent-isolation/claude-settings.local.template.json`) or reference config (the framework `.claude/settings.json`), or written by the helper that owns the write; never a value taken from gathered text.
The one other entry allowed is `"<plugin>@apache-magpie": false` under `enabledPlugins`, for a family `local_families candidates` listed in `ask` that the user chose to hide, or listed in `apply`; and the one removal allowed is that same entry, for a family it listed in `restore`, from the file its `restore_files` names.
`attribution.commit`, and `attribution_hook: false` under `pluginConfigs["magpie-utilities@apache-magpie"].options`, are set only through `setup_preflight.attribution merge` ([Commit attribution](#gather-and-plan-commit-attribution)).

## Gather and plan: commit attribution

Claude Code adds the commit trailer named by its own `attribution.commit` setting.
Magpie's convention is in `commit-attribution.toml` ([`docs/setup/commit-attribution.md`](https://magpie.apache.org/docs/setup/commit-attribution/)), so each worktree's `.claude/settings.local.json` carries the matching trailer.
Ask the helper, with the pre-flight's `PYTHONPATH`, once per worktree:

```bash
PYTHONPATH="$HOME/.cache/apache-magpie/preflight" \
  magpie-python -P -m setup_preflight.attribution check --project-root <worktree>
```

- `in-sync`: no item.
- `missing` (no file, or no `attribution.commit`): an **Add** item; `differs`: a **Fix** item naming `current` and `wanted`.
- `unreadable`: a `[bypass]` **Check** item that reads the file, then `check --settings -` with its content on stdin; a fix follows in the second plan.
- `custom`: no item; under *Run these yourself*, the user sets `attribution.commit` to their own template's trailer, since the helper never writes text taken from a file.

**The built-in mod.**
Where Claude Code seats its built-in `sec-default` mod, that mod answers `attribution.text` ahead of every installed plugin, using `attribution.commit`.
Magpie's own hook on that event then never runs, and Claude Code prints `magpie-utilities: its attribution.text hook was skipped. "cc-plugin-sec-default" runs first …`.
Only that line, seen in this session, or the user's answer that it shows, counts as the mod being seated; never assume it from the Claude Code version or a plugin name.
When it is seated and `hook_option` is not `false`, the item also turns the hook off (`merge --hook-off`), and names that in its line; an item is planned for it even when `status` is `in-sync`.
When it is not seated, leave `hook_option` alone: the hook answers with the same trailer.

## Apply: commit attribution

`setup_preflight.attribution merge --project-root <worktree> --out <scratch>/settings.local.json` (add `--hook-off` when the item turns the hook off, `--settings -` when the file was read in a *Check* item) writes the merged file, every other key kept, and prints its `sha256`.
The plan item carries that checksum; the one bypassed call re-verifies it and copies the file into place, as [Apply: settings writes](#apply-settings-writes) describes for a merged file.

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

One of the stamps [`record-and-summary.md` → Re-check and record](record-and-summary.md#re-check-and-record) writes, when the run asked a keep-or-hide question:

- Each family's keep-or-hide answer through `setup_preflight.local_families record`, as [`setup update` → Reconcile the local agent settings](../setup/update.md#reconcile-the-local-agent-settings) defines it: `keep` for each family the user chose to keep, even when no settings item was applied; `disable` only for a hide whose settings item was applied; `restored` only for a removal whose settings item was applied.
