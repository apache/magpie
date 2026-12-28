<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Fetch queries

Companion to [`SKILL.md`](SKILL.md). Field list for classification and per-tracker query patterns for Step 1 — fetch open issues and issues closed in the `since:` window.

- `number`, `title`, `createdAt`, `updatedAt`, `labels` (names),
  `state`, `assignees` (count), `comments` (count), `milestone` (title),
  `author` (login).

| Tracker | Query pattern |
|---|---|
| GitHub Issues | `gh issue list --repo <upstream> --state open --json number,title,createdAt,updatedAt,labels,comments,assignees,milestone --limit 1000` |
| JIRA | JQL: `project = <issue-tracker-project> AND statusCategory != Done ORDER BY created DESC` with the fields above |
| Other | Project-specific query from `<project-config>/issue-tracker-config.md` |

Also fetch issues closed in the last `since:` window (default: 7 days)
for the closed-this-week count:

| Tracker | Query pattern |
|---|---|
| GitHub Issues | `gh issue list --repo <upstream> --state closed --search "closed:>=YYYY-MM-DD" --json number,closedAt,labels --limit 1000`, with the `since:` date in UTC |
| JIRA | JQL: `project = <issue-tracker-project> AND statusCategory = Done AND resolved >= -7d` |

JIRA issues closed without a resolution date are not in this count.

Paginate until exhausted. Batch size of 100 is safe.
If a `gh issue list` returns exactly `--limit` issues, report the count as partial.
