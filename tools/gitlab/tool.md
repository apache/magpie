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
| CI Pipeline Status | `magpie-gitlab pipeline status <project> <pipeline_id>` |
| List authored commits | `magpie-gitlab commit list-authored <project> <username>` |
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
  For `commit list-authored`, `--limit` sets the maximum number of matching commits in `items` (default 30).
  The query scans up to 10 GraphQL pages of 100 commits each.
  It returns `capped: true` if the page cap stops the search before it finds the requested matches and more history remains.
- `--state <choice>`: Filter items by state:
  - For `issue list`: `opened` (default), `closed`, `all`.
  - For `mr list`: `opened` (default), `closed`, `locked`, `merged`, `all`.
- `--body-file <path>`: Read issue description or comment text from a UTF-8 file.
- `--yes`: Required explicit confirmation flag for mutating commands (`issue create`, `issue edit`, `issue label`, `issue comment`, `issue close`).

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
