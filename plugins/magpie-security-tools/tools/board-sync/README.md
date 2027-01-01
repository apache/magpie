<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [`board-sync`](#board-sync)
  - [Prerequisites](#prerequisites)
  - [How to use](#how-to-use)
  - [Configuration](#configuration)
  - [Rules](#rules)
  - [Tests](#tests)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# `board-sync`

**Capability:** substrate:analytics

**Harness:** agnostic

Plans the changes that bring a GitHub Projects board in line with its issues and pull requests: the column of each item, its swimlane, open items the board lacks, and closed ones to archive.
It reads what the vetted reads saved and writes request files; it never calls GitHub.
[`issue-board-sync`](https://github.com/apache/magpie/blob/main/plugins/magpie-issue/skills/board-sync/SKILL.md) runs it, shows the plan and sends the requests once the maintainer confirms.

## Prerequisites

- **Runtime:** Python 3.14+, stdlib only; run via `uv run --project <framework>/tools/board-sync`.
- **CLIs:** None beyond the runtime.
- **Credentials / auth:** None. The skill's reads and writes use the maintainer's own `gh` login with the `project` scope.
- **Network:** None; reads saved JSON files only.

A workflow's own `GITHUB_TOKEN` cannot do this for an organization's board: it is scoped to the repository and cannot access Projects.

## How to use

List the reads a run needs, each a [vetted operation](https://github.com/apache/magpie/blob/main/tools/vetted-ops/README.md#the-issue-board-sync-reads) with the name to save it under:

```bash
uv run --project <framework>/tools/board-sync board-sync reads --config <board-sync.toml> [--board <number>]...
```

Then plan from the saved answers:

```bash
uv run --project <framework>/tools/board-sync board-sync plan --config <board-sync.toml> \
  --saved-dir <directory> --out <directory> [--board <number>]...
```

`plan` prints the changes, the points a person should decide, and the request files to send in order, as `apply-<board>-<NN>-<kind>.json`.
The files of an earlier plan for the same board are removed first.
The exit code is 0 when every board was planned, 1 when one was not (the output says why), and 2 for a usage or configuration error.

## Configuration

`board-sync.toml` names the boards, their columns and their swimlanes; [the template](https://github.com/apache/magpie/blob/main/plugins/magpie-setup/templates/board-sync.toml) explains each key.
It holds names only: ids are looked up on every run.

## Rules

| Item | Column |
|---|---|
| closed or merged | `done`, then archived when `archive_closed` is set |
| in a `keep` column | stays |
| open pull request | `in_review`, or `in_progress` for a draft |
| open issue with an open pull request that closes it, or some sub-issues done | `in_progress`, from no column, a `waiting` one or `done` |
| other open issue | stays; `waiting` when it has no column or sits in `done` |

- A swimlane is filled from the item's labels when it is empty, by the first match in `order`.
  A lane that is already set is never replaced.
- Lanes the field lacks are added only with `add_options`, in a request that sends every existing option back with its id, because GitHub clears an option that is left out from every item.
  Items go into a new lane on the next pass.
- An open item in scope that the board lacks is added, and gets its column and lane on the next pass.
  One that somebody archived is only reported.
- An issue that looks finished, one that an open pull request only mentions, and an item outside the board's scope are reported, never changed.

A board that holds an item from a repository `repositories` does not list is refused as a whole, without naming the item: it may be a private tracker's board.
A read that stops before the last page, or holds an error, is refused too.
Titles are escaped and stripped of hidden characters before they are printed.

## Tests

```bash
uv run --project tools/board-sync --group dev pytest
```
