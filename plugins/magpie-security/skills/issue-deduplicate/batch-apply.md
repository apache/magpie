<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Applying confirmed merges as one batch

Step 5 follows this file when the policy batches private-tracker writes.
Every merge in the batch was shown in full and confirmed first; the batch replaces the prompt per write, never the confirmation.
`<sm>` is the `security-management issue-deduplicate` command of [`SKILL.md`](SKILL.md#prerequisites), and `<workspace>` is the vetted-ops workspace `vetted-op-read policy` prints.

1. **Several duplicates of one tracker share one body.**
   Run `merge-body` once per duplicate, each time on the body the previous one printed; the last body holds them all.
2. **Re-read before the batch.** Read every kept and dropped tracker again.
   When one changed since the confirmation, leave its merge out, or build it again and have it confirmed again.
3. **Plan.** Write `{approval, workspace, tracker, merges}` and run `<sm> batch-plan`.
   Each merge is `{keep, drop, items, material, blockers}`: the sides as for `apply-plan`, the confirmed `items` as numbers,
   and as `material` the files of the [carried-over comments](merge-templates.md#step-5--carry-the-duplicates-material-over), when that item was confirmed.
   A merge that keeps the duplicate's CVE ID (item 7) adds `cve_id`, `retract_cve`, `unused_action` and `keep_cve`, as for `apply-plan`.
   On `mode: single`, go back to Step 5's single steps.
4. **Write the files** the plan lists with the Write tool: `dedupe-<keep>-body.md`, and per duplicate `dedupe-<drop>-kept.md` and `dedupe-<drop>-dropped.md`, the two rollup entries; and each of `kept_files` with the `text` it carries.
5. **Check.** Write the `manifest` to its `manifest_path`, run its `check`,
   and show the user the summary with what the batch `closes` and what `stays_open`.
6. **Run** its `run` with the `digest` that `check` printed, as a command line of its own.
7. **On a `stopped` report**, read the tracker of the `unknown` entry before anything else,
   tell the user which writes ran and which did not, and resume with the report's `resume` command,
   as [vetted-ops: Batches of private-tracker writes](../../../../tools/vetted-ops/README.md#batches-of-private-tracker-writes) describes.
   Never rebuild the manifest whole: a comment that landed would post again.
8. **Afterwards**, do what `after` lists with `apply-plan`: item 6, the CVE JSON, once per kept tracker, and an item 7 that retracts, behind its own gate.

A refusal that names the caller means the policy lacks one of this caller's grants (`issue-add-label` and `issue-close` are needed here, and `body-field-set` and `issue-remove-label` to keep a CVE ID).
Tell the user which grant to add, and how; never borrow another skill's caller.
