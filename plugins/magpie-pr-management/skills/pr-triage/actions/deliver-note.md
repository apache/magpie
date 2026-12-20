<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Delivering the maintainer-triage note

Every contributor-facing action delivers its text the same way.
The body is rendered, never written by hand: the renderer substitutes every placeholder, keeps the marker strings verbatim, links every `#NNN`, and lets the PR author be the only `@`-mention.
Follow the [action recording protocol](../recovery.md#action-recording-protocol) for each write.
Prepare the exact change once, perform it, then verify and checkpoint the result before preparing the next write.

## 0. Optimistic lock

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save liveness-<N>.json gql-pr-liveness <N>
uv run --project <framework>/tools/pr-management pr-management triage guard <action> --pr <N> --head <head_sha> --saved-dir <workspace>/saved
```

`proceed: false` with `reroute: reclassify` → the contributor pushed since the sweep; re-classify the PR (see [`interaction-loop.md#step-4--execute`](../interaction-loop.md#step-4--execute)) before delivering anything.

## 1. Render

Use `<scratch>` as `<note_dir>` for previews and the default `pr-body` channel.
For an action that will post a comment (classify's `config.feedback_channel` is `comment`, or the action is `flag-suspicious`),
prepare a private `<note_dir>` **before the action's first write**.
Use the directory printed by this command, and stop the action if it fails.

```bash
mktemp -d <workspace>/triage.XXXXXXXX
```

```bash
uv run --project <framework>/tools/pr-management pr-management triage render --saved-dir <workspace>/saved \
  --pr <N> --action <action> --row <row> --viewer <viewer> \
  --out-dir <note_dir> --details-json <scratch>/pr-<N>-details.json
```

Write the group entry's `details` object from the classify output to `<scratch>/pr-<N>-details.json` first.
The result names the `body_file`, the `channel`, whether to `assign_author` / `unassign_author`, and a `preview`.
Show the maintainer the preview and the channel before the mutation: under `pr-body` the note folds into the description (only the author is notified); under `comment` it posts as a comment (every subscriber is notified).
Never edit the rendered body to add a mention, and never post a `warnings` entry about an unresolved placeholder — fix the config value instead.
To keep a handle live, it goes in the project's `mention_allowlist`, or — when the maintainer asks for it on this one note — `--allow-mention <login>` on the render and `MAGPIE_ALLOW_MENTIONS=1` on the posting command.

## 2a. Channel `pr-body` (default) — fold into the description

Read the current body just before writing, so an author's edit since the sweep is not lost:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage --save body-<N>.json pr-view-with-body <N>
uv run --project <framework>/tools/pr-management pr-management triage fold --current-body <workspace>/saved/body-<N>.json \
  --block <body_file> --out <scratch>/pr-<N>-newbody.md
gh pr edit <N> --repo <upstream> --body-file <scratch>/pr-<N>-newbody.md
```

`triage fold` removes any existing `pr-triage-fold` span and appends the new one, so the description always carries exactly one current note.
It stamps the note's `triaged=` with the time it runs, and the fold only counts as a triage marker when the edit lands within five minutes of that stamp: run it after the preview is approved, immediately before `gh pr edit`.
The `block` it prints is the exact block written; the recovery journal's `fold` change records that, not the rendered `body_file`.

## 2b. Channel `comment`

If the approved preview is in `<scratch>`, copy it unchanged to the private `<note_dir>` and pass that copy as `<body_file>`.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-comment <N> <body_file>
```

`pr-comment` consumes the rendered file on success.
Capture the comment ID from the returned URL for [recovery](../recovery.md).
On refusal, failure or uncertain delivery, stop before assignment and reconcile the recorded action before retrying.

## 3. Assignment

When the render result says `assign_author: true`:

```bash
gh pr edit <N> --repo <upstream> --add-assignee <author>
```

and `--remove-assignee <author>` when it says `unassign_author: true` (the ready-for-review flip).
Never assign or `@`-mention a maintainer.
The `mention` guard checks `gh pr edit --body*` and `pr-comment` using the `pr-triage-fold` block and the `<!-- pr-triage -->` line, so preserve both markers.

## 4. Return to the parent action

Return to the parent action file for any remaining close, label or other operations.
Do not finish the action inside note delivery: for example, `close` closes and labels only after this file returns.
The parent finishes its journal on completion or the stop/error path, including partial execution.

## Label names

The commands in these files show the framework's default label strings.
Use the adopter's: the classify output's `config.ready_label`, and the `quality_violations_close` / `suspicious_changes` values in `<project-config>/pr-management-config.md`.
