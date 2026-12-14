<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Step 4 — Advisory close-out apply items

Part of the Step 4 apply loop in [`apply-and-push.md`](apply-and-push.md), which says when to read this file.

- **Wrap-up comment (post-close, informational only):** load
  [`tools/<cve-tool>/release-manager-wrap-up-comment.md`](../../../../tools/cve-tool-vulnogram/release-manager-wrap-up-comment.md)
  and post it as the **last** action of the *Advisory archived on `<users-list>`* combined apply,
  right after sync has (a) archived the tracker from the project board via `archiveProjectV2Item` and (b) closed the milestone if the just-closed tracker was the last open sibling.
  **The comment is purely informational** — a timeline marker confirming what sync did, **not** a ping for residual manual actions:
  the RM has none left after sending the advisory email.

  Placeholders: `CVE_ID`, `RM_HANDLE` (from the release-manager identity resolved in Step 1f / `release-trains.md`),
  `PUBLISH_TIMESTAMP` (from the just-completed push of the regenerated record at `publish-ready`),
  `ADVISORY_URL` (the archive URL captured in the same apply), and the conditional `MILESTONE_BULLET`.

  **`MILESTONE_BULLET` is the only conditional in the template.**
  When sync's milestone-close action fired in the same apply (the just-closed tracker was the last open sibling on its milestone),
  substitute a one-line *informational* note — not an ask:

  ```text
  Milestone [`<ms-title>`](https://github.com/<tracker>/milestone/<ms-number>) closed automatically (every tracker on it is now done).
  ```

  This needs no extra call:
  the apply already knows whether the `milestone-close` call ran (it fired only after its open-sibling count came back `0`),
  and `<ms-number>` / `<ms-title>` are the tracker's milestone from the [Step 1a](gather.md#1a-read-the-github-issue) fetch.
  When the close did not fire, or the tracker has no milestone, substitute an empty string.

  Write the substituted template to a temp file and POST a fresh comment;
  there is no PATCH recovery for this template (the tracker is already closed).
  Idempotency keys on the marker `<!-- apache-magpie: release-manager-wrap-up v1 -->`:
  if it is already on the tracker, skip the post entirely.
  Apply the same bare-name → `@handle` scrub before posting.
- **Advisory-records update:** run the confirmed commands from the 2b item one at a time, in order, each as a plain command,
  and stop at the first that fails —
  the clean check exits `1` when the working copy has unrelated changes, and a branch other than the configured one is a stop too.
  The `--apply` re-run recomputes the change on the updated working copy; if its file list differs from the confirmed one, stop and show the new diff.
  After the `commit` (and on Git the `push`) succeeds, post a status comment from a temp file:
  line 1 is the marker `<!-- apache-magpie: advisory-records v1 -->`, then one sentence naming the file(s) and the commit,
  then the ticked item `- [x] <!-- apache-magpie: security-pages-checklist v1 --> Project security pages updated with CVE_ID`,
  which records the security-pages step as done.
  In pull-request mode, after the `commit` and before the `push`, run the adversarial review in [`pre-pr-adversarial-review.md`](pre-pr-adversarial-review.md)
  over the site working copy (`--repo-dir`), against the base branch, with the pull request's title and the body file the `--apply` run wrote;
  a finding the user wants acted on stops the run before anything is pushed.
  The comment follows a successful `gh pr create` (or records the pull request Step 1g found, for `record_pr`):
  line 1 is the same marker, then one sentence naming the file(s) and the pull request's full URL, which later syncs read back,
  and no checklist item — the record is live only once the pull request merges, which the `advisory-records-merged v1` comment records.
  A batch ([`post-advisory-records.md`](post-advisory-records.md), several trackers announced in one run) posts this comment on **every** tracker it recorded,
  each naming that tracker's own file and the one shared pull request URL; a tracker the planner left out (already on the site) gets none.
  A failed command posts nothing; report it in the recap with the command's output.
  If the push succeeded but `gh pr create` failed, say so and offer only that command again, on the user's confirmation:
  the branch is already on the fork, so re-running the earlier commands would stop at `new-branch`.
  Through `vetted-op-git` the same order holds: run each call as printed, with the literal `~`, put the commit `git-fetch` printed in place of `<start-sha>`,
  stop when `vetted-op-checks` reports a failure, and give the adversarial review the worktree as `--repo-dir`;
  the status comment names the URL `git-pr-create` printed, and a failed `git-pr-create` after a successful push is offered again on its own.
  In the *Advisory archived on `<users-list>`* combined apply, this item runs after the CVE JSON has been regenerated and pushed:
  regenerate `<scratch>/<CVE-ID>.json` from the updated tracker first, so the `--apply` run writes the record the CVE tool now holds.
  A refresh posts the `advisory-records-refresh v1` comment instead, naming its pull request (or commit).
- **CVE record state after the advisory (`publish-ready`, never `public`):** the project's side ends at `publish-ready`.
  Once the archived advisory URL is captured, the regenerated CVE JSON comes out at `publish-ready` (Vulnogram `READY`) with the URL as a `vendor-advisory` reference,
  and the Step 5 re-push lands it there. **Do not move the record to `public`, and do not run `cve-tool publish` to get it there.**
  In the ASF CVE tool the administrators' `READY` → `PUBLIC` move *is* the submission to `cve.org`:
  a move to `PUBLIC` made by anyone else submits nothing, takes the record out of the queue the administrators work from, and leaves it sitting in `PUBLIC` with nothing on `cve.org`.
  Both write paths enforce it: the push (`cve-record-update`) refuses any move into `public`, and `cve-tool publish` refuses unless `cve.org` already has the record `PUBLISHED`,
  failing closed when the CVE Services API cannot be reached; no flag skips either check.

  `cve-tool publish` is left for one catch-up case only: `cve.org` already shows the record `PUBLISHED` while the CVE tool still shows `review-ready` or `publish-ready`.
  Propose it then, never before:

  ```bash
  uvx --from ~/.claude/magpie/security-tools/cve-tool cve-tool publish --cve-id <CVE-YYYY-NNNNN> --pmc <pmc> --allow-state review-ready --allow-state publish-ready
  ```

  Every `cve-tool` record command in this file takes `--pmc <pmc>`, with `<pmc>` the project's `cna_private_owner` from `<project-config>/project.md`,
  so a user holding tokens for several PMCs always uses this project's.

  Exit codes match `record-update` (2 = token expired, 3 = unexpected state, 5 = save failed, 6 = other API error, 7 = unexpected envelope),
  plus 4 = no `vendor-advisory` reference and 9 = `cve.org` has no published record (or could not be checked).
  A later sync reads `cve.org` and records the record going live there ([`cve-regen-push.md`](cve-regen-push.md)); nothing in the close-out waits on it.
- **Advisory short-summary extraction:** when the *Advisory archived on `<users-list>`* combined apply fires (Step 2b row),
  fetch the archived advisory email body from the `<mail-archive-url>` archive
  and extract the public-facing short summary into the *Short public summary for publish* body field **before** the Step 5 JSON regen,
  so the published text lands verbatim in the re-pushed JSON.

  Heuristic — from the archive entry's JSON, take the prose block between the CVE header line (matching `^CVE-\d{4}-\d+:`)
  and the first *Affected version range:* / *Affected versions:* block,
  trim leading/trailing blank lines, and collapse internal blank runs to a single blank line.
  Surface the extracted summary in the Step 2 proposal so the user can spot over- or under-extraction before the body-field update applies;
  accept a free-form override at re-confirmation if the heuristic misfires.
