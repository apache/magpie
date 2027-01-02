<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**

- [GitLab Tool Adapter](#gitlab-tool-adapter)
  - [Operations catalogue](#operations-catalogue)
  - [Options and flags](#options-and-flags)
  - [Confidentiality](#confidentiality)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# GitLab Tool Adapter

Operations catalogue mapping for GitLab tracker, source control, and merge requests.

## Operations catalogue

`mr discussions --normalized` and `mr normalize-discussions` return `comments` in input order with `author` (username), `date` (`created_at`), `body` and `kind`.
Missing values become `null`.
User notes have kind `comment`.
The system notes `approved this merge request` and `requested changes` map to `approval` and `change-request` respectively.
Other system notes are skipped.
`participants` lists distinct usernames in sorted order.
`unresolved_count` counts each thread once if any user note has `resolvable: true` and `resolved: false`.
Standalone comments (`individual_note: true`) are excluded from that count.

| Operation | GitLab command |
| --- | --- |
| Read repository metadata | `magpie-gitlab repo get <project>` |
| Read issue body | `magpie-gitlab issue get <project> <issue_iid>` |
| List issues | `magpie-gitlab issue list <project>` |
| Create issue | `magpie-gitlab issue create <project> --title <text> [--body-file <path>] [--label <name>...] --yes` |
| Edit issue | `magpie-gitlab issue edit <project> <issue_iid> [--title <text>] [--body-file <path>] --yes` |
| Label issue | `magpie-gitlab issue label <project> <issue_iid> [--add-label <name>...] [--remove-label <name>...] --yes` |
| Comment on issue | `magpie-gitlab issue comment <project> <issue_iid> --body-file <path> --yes` |
| Close issue | `magpie-gitlab issue close <project> <issue_iid> --yes` |
| List MRs | `magpie-gitlab mr list <project>` |
| Read MR | `magpie-gitlab mr get <project> <mr_iid>` |
| Read MR status (`status(id)`) | `magpie-gitlab mr status <project> <mr_iid>` |
| MR Diff | `magpie-gitlab mr diff <project> <mr_iid>` |
| MR Commits | `magpie-gitlab mr commits <project> <mr_iid>` |
| List MR Pipelines | `magpie-gitlab mr pipelines <project> <mr_iid>` |
| List MR Discussions | `magpie-gitlab mr discussions <project> <mr_iid>` |
| Read `get_discussion(id)` | `magpie-gitlab mr discussions <project> <mr_iid> --normalized` |
| Normalize saved MR discussions offline | `magpie-gitlab mr normalize-discussions < discussions.json` |
| Post MR review (`post_review`) | `magpie-gitlab mr review <project> <mr_iid> --verdict <comment\|approve\|request-changes> --body-file <path> [--expected-sha <sha>] --yes` |
| Land MR (`land`) | `magpie-gitlab mr land <project> <mr_iid> [--strategy <merge\|squash\|rebase>] --expected-sha <sha> --yes` |
| Reject MR (`reject`) | `magpie-gitlab mr reject <project> <mr_iid> --reason-file <path> --yes` |
| CI Pipeline Status | `magpie-gitlab pipeline status <project> <pipeline_id>` |
| Activity: list filed issues | `magpie-gitlab activity list-filed <project> <person> --since <ISO> --end <ISO>` |
| Activity: list triaged issues | `magpie-gitlab activity list-triaged <project> <person> --since <ISO> --end <ISO> [--pushback-phrase <text>...] [--maintainer <username>...]` |
| Activity: list commented issues | `magpie-gitlab activity list-commented <project> <person> --since <ISO> --end <ISO> [--pushback-phrase <text>...] [--maintainer <username>...]` |
| Activity: list created issues | `magpie-gitlab activity list-created <project> --since <ISO> --until <ISO>` |
| Activity: first maintainer reply | `magpie-gitlab activity first-reply <project> <issue_iid> --maintainer <username>...` |

For `activity list-triaged`, GitLab counts the person's comments (not system notes) on other people's issues; label and state changes are exposed as GitLab resource events and are not included.
`activity first-reply` requires at least one `--maintainer` username and always skips the issue's author.

`mr status` reads the same MR as `mr get` and returns only the [change-request status fields](../change-request/README.md#statusid-to-state-checks-mergeable).

- `state` gives `changes-requested` precedence on an open MR.
  Otherwise, `approved` requires both `approved: true` and a nonempty `approved_by` from `/approvals`.
  Without confirmed approval, including when that endpoint returns 401, 403 or 404, comments or unresolved discussions yield `under-review`.
  Other open MRs yield `open`.
  Merged and closed MRs map to `landed` and `rejected` respectively.
  Locked or unrecognized states map to `unknown`.
- `checks` uses `head_pipeline.status`, falling back to `pipeline` when the response omits `head_pipeline`.
  Success maps to `passing`, failure or cancellation to `failing`, and active or waiting pipelines to `pending`.
  Skipped, unavailable or unrecognized results map to `none`.
- `mergeable` is `conflicting` for an explicit conflict on an open MR and `clean` when GitLab confirms it can merge.
  [GitLab checks mergeability asynchronously](https://docs.gitlab.com/api/merge_requests/#merge-status).
  Pending checks, other blockers and non-open MRs yield `unknown`.

## Options and flags

- `--limit <int>` caps the total number of items returned for paginated endpoints (`issue list`, `mr list`, `mr diff`, `mr commits`, `mr pipelines`, `mr discussions`).
  The bridge follows `X-Next-Page` until it reaches the limit or runs out of results.
- `--state <choice>`: Filter items by state:
  - For `issue list`: `opened` (default), `closed`, `all`.
  - For `mr list`: `opened` (default), `closed`, `locked`, `merged`, `all`.
- `--yes`: Required explicit confirmation flag for mutating commands (`issue create`, `issue edit`, `issue label`, `issue comment`, `issue close`, `mr review`, `mr land`, `mr reject`); commands fail closed without sending any request when omitted.
- `--body-file <path>` / `--reason-file <path>`: Read UTF-8 issue, comment, review, or rejection bodies from disk so untrusted text is never passed via shell arguments.
- `--verdict <choice>`: Review verdict for `mr review` (`comment`, `approve`, or `request-changes`).
  GitLab REST API v4 has no native `request-changes` verdict, so `request-changes` opens a resolvable discussion thread prefixed with `Changes requested:`.
  `approve` posts the review note before calling `/approve` and reports a partial-outcome error if `/approve` fails.
- `--strategy <choice>`: Merge strategy for `mr land` (`merge` default, `squash`, or `rebase`).
  Because GitLab's `/merge` endpoint does not perform an inline rebase, `rebase` falls back to `merge` and reports both `strategy_requested` and `strategy_used`.
  `land` also returns `landed_ref` from the merge response (`merge_commit_sha`, `squash_commit_sha`, or `sha`) and derives `strategy_used` from the response when GitLab reports it.
- `--expected-sha <sha>`: Head commit SHA to guard against stale-head races. Required for `mr land`, optional for `mr review --verdict approve`.

Use these `mr list` options to narrow the review queue for [`list_open(filter)`](../change-request/README.md#list_openfilter-to-proposal_summary).
GitLab applies the filters together and orders matches by last update, newest first, before the bridge applies `--limit`.
The command returns the original GitLab MR records.

- `--author` and `--reviewer` take GitLab usernames.
- `--labels` takes a comma-separated list of labels, for example `--labels "bug,needs review"`.
- `--age-days N` includes MRs created at least N days ago.
  Use `--created-before` for a fixed cutoff instead.
- `--stale-days N` includes MRs last updated at least N days ago.
  Use `--updated-before` for a fixed cutoff instead.

Day counts are nonnegative integers measured in 24-hour periods.
Fixed cutoffs are inclusive ISO 8601 timestamps, for example `2026-03-01T12:00:00Z`.

## Confidentiality

*Confidentiality Note*: Never log personal access tokens. All payload
bodies are handled purely in memory and output in JSON format.
