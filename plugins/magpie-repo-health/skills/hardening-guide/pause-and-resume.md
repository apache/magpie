<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Pausing and resuming

Detail of [`hardening-guide`](SKILL.md): pausing, the pointer question and note, resuming with a reconcile, and finishing or discarding.
The session lives in the `hardening_guide` block of `repo-health-state.json`, in the personal layer of this checkout: gitignored, readable only by the user, and readable by any agent on this checkout.
It is the source of truth; the pointer note is only a reminder.

## Pausing

The maintainer pauses by picking *Pause here* or by saying "pause" or "stop" at any point.
Stop at once: ask no further question about the current step.

1. **Before Step 5, when no session is saved yet.**
   Once the depth is chosen, save the session without a plan:
   `repo-hardening-guide start --depth <depth> [--known-term <slug>]...` (no `--summary`; add `--replace` only after Step 0's *Start over*).
   The next run resumes it at the recorded step, without asking the learning question again, and Step 5 builds its plan with `reconcile`.
   A pause in Step 1 before any answer has nothing to save: say so.
2. **Inside `hardening-apply`.**
   Do not run its next command.
   Whatever it already did stays (a local commit, a pushed branch, a drafted request); record the measure with `mark --status in_progress` and a note naming what is done, as [walk.md](walk.md#handing-a-measure-to-hardening-apply) says.
3. Run `repo-hardening-guide pause --step <N>`, where `<N>` is the step the maintainer paused in (1 to 7).
4. Show the recap: the `recap` text, then one line each for what is done (`applied`, `verified`), what is in flight (`in_progress`, with its note), and the next measure.
   End with how to resume: *run the hardening guide again in this checkout; it re-checks the repository before going on.*
5. Then the pointer, below.

## The pointer question

Ask it only at a pause, only when the session's `pointer` is `unasked`, and only when this harness has a memory store that follows the user across machines.

**Which stores count.**
A memory store kept on a server for the user's account, such as a memory MCP server, counts.
A store on the local disk does not, Claude Code's built-in auto-memory under `~/.claude/projects/` included: it reaches no other machine or clone, and the state file already serves this checkout.
With no store, a local-disk store, or when unsure, skip the question and record nothing; `pointer` stays `unasked`, and nothing else depends on it.

**The question.**
First show [`learn/where-progress-is-saved.md`](learn/where-progress-is-saved.md) as written, at every depth: it compares the two places and says what each can and cannot do.
Then ask one structured question:

- *Yes, add the pointer* — run `repo-hardening-guide set-pointer memory`, then write the note below.
- *No, state file only* — run `repo-hardening-guide set-pointer none`.

The answer is saved and not asked again.
At any later pause, the maintainer can change it by saying so: run `set-pointer` with the new value, and remove the note when the new value is `none`.

## The pointer note

When `pointer` is `memory`, every pause writes (or replaces) one note for this repository in the cross-machine store, with exactly this text:

```text
Paused Magpie hardening guide for <upstream>, paused on <YYYY-MM-DD>.
To resume, run the hardening-guide skill in a checkout of <upstream> on the machine where it was paused.
```

`<upstream>` is the repository as `owner/name`; the date is the pause date in UTC.
Nothing else goes in the note: no measure ID, result, gap, plan, profile, project type or learning choice.
Those describe weaknesses not yet fixed, and the note leaves the machine.
Keep one note per repository: replace an earlier one rather than adding another.

When the harness has no access to the store at a later pause, finish or discard (another agent, another machine), say that the note in the store was not updated and that the maintainer can change or delete it there.

## Resuming

From Step 0, after `repo-hardening-guide resume`, which clears the recorded `step`: use the step Step 0's `show` printed.

**A session saved before its first audit** (empty `plan`, no `audit_checked_at`): pick up at its recorded step, up to Step 3, with the saved learning choice
(a step of 1 or 2 continues that step; a later or missing one continues at Step 3).
Step 5 then builds the plan with `reconcile` instead of `start`.

**A session with a plan** skips Steps 1 and 2, since the learning choice is saved:

1. Run Steps 3 and 4 of the skill again: the audit's configuration, profile, project type and checks.
   Ask no project-type question when the type is unchanged; under `asf`, pass the saved `review_policy` as `--review-policy` when the configuration records none.
2. Run `repo-hardening-guide reconcile --summary <scratch>/hardening-summary.json`.
3. Show the recap of what changed: each line of `changes` (now verified, back to pending, new within the target, moved to later, kept in progress beyond the target, dropped as opted out or no longer selected),
   then the `recap` text with the next measure.
   With no changes, say: *nothing changed since the pause.*
   When the profile differs from the saved one, say so first: the routes for the remaining measures change with it.
4. When the recorded step was 5, show the plan again and ask the Step 5 plan question; otherwise go to Step 6 at the next measure, at the saved depth.

A measure applied before the pause and still GAP stays `applied`: the change may not be merged yet.
Say so, and ask whether to look at it again now or leave it.
To look at it again, first run `repo-hardening-guide mark --measure <ID> --status pending`, then walk it as a pending measure:
the walk picks the next `pending` or `in_progress` item, so an item left `applied` is skipped.

## Finishing and discarding

- **Finish** (Step 7): `repo-hardening-guide finish`.
- **Discard** (Step 0): `repo-hardening-guide discard`; it removes only the guide block, and the audit results stay.

In both cases, when the session's `pointer` was `memory`, remove the pointer note for this repository from the store, so it no longer reminds the maintainer of a session that is over.
With `none` or `unasked`, there is nothing to remove.
