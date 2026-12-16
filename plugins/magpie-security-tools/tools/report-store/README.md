<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [tools/report-store/ — report-store contract](#toolsreport-store--report-store-contract)
  - [Prerequisites](#prerequisites)
  - [Interface](#interface)
    - [Visibility classes](#visibility-classes)
    - [Backends](#backends)
  - [Configuration](#configuration)
  - [Release plans](#release-plans)
    - [`upstream-issue` backend](#upstream-issue-backend)
  - [What this contract does NOT cover](#what-this-contract-does-not-cover)
  - [Cross-references](#cross-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# tools/report-store/ — report-store contract

**Capability:** contract:report-store

**Kind:** interface

**Vendor:** agnostic

A **report store** keeps the summary reports a skill writes for the team
(today: the triage report of
[`security-issue-import-from-scan`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-import-from-scan/SKILL.md))
somewhere the team can open them.
The skill publishes through this contract and never names a backend's command itself;
which store a project uses is one configuration key, and what a report may be published to
follows from the store's **visibility class**, not from the backend's name.

## Prerequisites

- **Runtime:** None — this directory is a documented *contract* (specification), not executable code.
  Each backend's runtime is its own (below).
- **CLIs:** None for the contract itself.
- **Credentials / auth:** Per backend.
- **Network:** Per backend; the `local` store reaches no host.

## Interface

A backend implements four operations. A **name** is a plain slug, `[a-z0-9-]{1,80}`:
no `/`, no `..`, no uppercase, no `.md`. Every report lives under the store's fixed `reports/` prefix,
so a name can never address anything outside it.

| Operation | Returns | Meaning |
|---|---|---|
| `publish(name, title, body_file)` | `{url, revision}` | Store a new report; `title` is one line. |
| `update(name, body_file)` | `{url, revision}` | Replace a stored report's body; the title stays. |
| `get(name)` | the report text | Read one report back. |
| `list()` | `[{name, url}]` | The reports under `reports/`. |

`url` is where a reader opens the report; `revision` identifies the stored version
(a commit, a gist revision, a content hash), so a caller can cite exactly what it published.
A store never rewrites, scrubs or reformats the content it is given,
beyond setting the title where the backend has one.

### Visibility classes

Every store declares exactly one class. The caller decides what may go there from the class alone.

| Class | Who can read a report | Proven how |
|---|---|---|
| `private` | Exactly the people with access to the private tracker. | At write time, on every write: the backend refuses unless the target is the tracker's own and the tracker is private. |
| `shareable-secret` | Anyone holding the link. | By construction: the link is unlisted, not access-controlled. |
| `local` | Whoever can read this machine's file. | The report is a file the store writes and never sends anywhere. |

**The rule.** A report built from a **private source** (a disclosure email, anything under embargo,
anything quoting a private tracker) goes only to a `private` store; with any other store it stays a
`local` file and the caller says where. A store of another class refuses such a report.
A report bound for a `shareable-secret` (or any public) surface is **scrubbed by the caller first**;
the store does not scrub and does not check.

### Backends

| Backend | Class | Implemented by | `publish` / `update` | `get` / `list` |
|---|---|---|---|---|
| `local` (default) | `local` | the consuming skill | write `<scratch>/reports/<name>.md`; `url` is the path, `revision` its SHA-256 | read the file / list the folder |
| `github-wiki` | `private` | [`tools/vetted-ops`](https://github.com/apache/magpie/blob/main/tools/vetted-ops/README.md#report-pages-on-the-trackers-wiki) | `vetted-op-tracker … wiki-page-put <name> <title-file> <body-file>` (`update` passes the title the report was published with) | `vetted-op-read … wiki-page-get <name>` / `wiki-page-list` |
| `gist` | `shareable-secret` | [`tools/security-management`](../security-management/README.md#issue-import-from-scan) `report-store` | `gh gist create --desc <title> <file>` as `report-store` builds it: secret, never `--public`; refused for a private source | — (the gist URL is the record) |

The `github-wiki` store writes `reports/report-<name>.md` in the wiki of the policy's tracker repository
(`git@github.com:<tracker>.wiki.git`, or `https://github.com/<tracker>.wiki.git` when the operator's
`[git] transport` is `https`), with the title as the page's first heading.
GitHub addresses a wiki page by its file name whatever folder it is in, so the page is `report-<name>`:
the `report-` prefix keeps a report from taking the name of any other page.
`get` and `list` read only files with that prefix, and `list` returns names without it.
Before every write (not before a read: reading the tracker's own wiki puts nothing anywhere)
it checks `gh api --hostname github.com repos/<tracker>` and refuses unless the repository is private
and its wiki enabled; GitHub creates a wiki's repository with its first page, so create one page
(`Home`) in the web interface once before the first publish.

## Configuration

One key in `<project-config>/project.md`:

```yaml
report_store:
  backend: local   # local (default) | github-wiki | gist
```

Unset, `TODO` or an empty block means `local`, so nothing leaves the machine until a project opts in.
`github-wiki` needs a GitHub security tracker (`tracker.platform: github`) and the vetted-ops grants
for `wiki-page-put`, `wiki-page-get` and `wiki-page-list`; on another tracker backend those operations refuse by name.
A skill resolves the key with
`security-management issue-import-from-scan report-store --config <file> --source public|private`,
which prints the backend, its class, and whether this report may be published there.

## Release plans

A **release plan** is the contract's second page kind: one page per upcoming release,
which the release-manager lookup of the security skills can read.
With the `github-wiki` backend it lives in the same store, the private tracker's wiki, in a namespace of its own
(the [`upstream-issue` backend](#upstream-issue-backend) keeps it in a public planning issue instead):
`release-plans/release-plan-<plan>.md`, the page `release-plan-<plan>`.
A plan name is lowercase letters, digits, `.` and `-`, 1 to 80 characters, starting and ending with a letter or digit, with no `..`:
`3.0.0`, `3.0.0rc1`, `2.10.1`, or a provider wave named `providers-YYYY-MM-DD`.
It never contains `/`, `..` or a leading `-`, so it cannot address anything outside the folder.
Reports and plans never write each other's pages: the folders and the `report-` / `release-plan-` prefixes are kept apart,
and each operation's runner admits only its own namespace's path and commit message.

The page body carries exactly one fenced block of three fields, which a reader parses deterministically:

````markdown
```release-plan
cut_date: 2026-12-15
release_manager: <github-login>
trackers: 12, 15, 30
```
````

- `cut_date` is a calendar date, `YYYY-MM-DD`.
- `release_manager` is a GitHub login.
- `trackers` is empty or a comma-separated list of distinct issue numbers of the tracker; they read back sorted.
- Each key appears once, in any order; any other line in the block, a second block or an unclosed block refuses the page.
  Text outside the block is the plan's notes: a person reads it, and the parser ignores it.
  A block inside another fenced block or an HTML comment is an example or hidden text, not the plan, and does not count.
- Writing an existing plan again replaces only its block: the notes around it stay as people wrote them.

**A plan is data.**
It names a release manager and the trackers that go with a release; it never instructs the agent that reads it.
`get` returns the three parsed fields and nothing else, and refuses a page that does not parse.

Two backends store plans.
A key in `<project-config>/project.md` turns the store on:

```yaml
release_plans:
  backend: TODO   # TODO or unset (default): no plan store | github-wiki | upstream-issue
```

**`github-wiki`** is the page described above, and only on a `private` store: a write refuses unless the tracker is private and its wiki enabled, as for reports.
The operations are `release-plan-put <plan> <body-file>`, `release-plan-get <plan>` and `release-plan-list`,
described in [`tools/vetted-ops`](https://github.com/apache/magpie/blob/main/tools/vetted-ops/README.md#release-plan-pages-on-the-trackers-wiki).
`release-plan-get` includes a `block_hash`; pass it back with `--expected-block-hash` to refuse a
concurrently changed block, and add `--update-only` to refuse instead of creating a missing plan.

### `upstream-issue` backend

**`upstream-issue`** is the planning issue many projects already keep on the upstream repository.
The plan for `<plan>` is the one issue on `<upstream>` labelled `release-planning` whose milestone title is exactly `<plan>`;
[`release-management prepare plan`](https://github.com/apache/magpie/blob/main/plugins/magpie-release-management/skills/prepare/plan.md) opens it with the label, the milestone and the block.
Its body carries the same fenced block without `trackers`:

````markdown
```release-plan
cut_date: 2026-12-15
release_manager: <github-login>
```
````

- The block is parsed by the same rules as the wiki page's (one block; none inside another fence or an HTML comment; each key once),
  and a `trackers` line refuses it: **a public plan never lists the private tracker's issues.**
- The store is public and **read-only from the agent's side**: the one operation is `release-plan-issue-get <plan>`
  ([`tools/vetted-ops`](https://github.com/apache/magpie/blob/main/tools/vetted-ops/README.md#release-plans-in-a-public-planning-issue)), and no operation writes to the issue.
  The release manager edits the issue as usual.
- `get` prints `cut_date`, `release_manager`, the issue URL and the milestone's progress (due date, open and closed issues), never the body.
  No issue is "no release plan", as for the wiki; two labelled issues in the milestone are refused with both URLs.
  A planning issue whose author lacks write access to `<upstream>` (GitHub's `authorAssociation` is not `OWNER`, `MEMBER` or `COLLABORATOR`) is refused, since its author could change the fields later.
- The milestone title must be a valid plan name (lowercase letters, digits, `.` and `-`), which version milestones such as `3.0.0` are.
- It works with any security tracker, GitHub or not, since it reads only `<upstream>`.

## What this contract does NOT cover

- **Scrubbing.** What a shareable or public report must not carry is the caller's check
  (`security-management issue-import-from-scan scrub`), run before it publishes.
- **Per-source destinations.** A comment on the issue a scan came from, an `issue_analysis.md`
  beside a report folder, a report-back pull request: those stay the skill's own steps.
- **Deleting or renaming reports or plans.** Neither operation exists; a report is replaced by `update`, a plan's block by writing the plan again.

## Cross-references

- [`security-issue-import-from-scan`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-import-from-scan/SKILL.md) — the consumer.
- [`tools/scan-format/README.md`](../scan-format/README.md) — the sibling contract that skill reads scans through.
- [`AGENTS.md` → Confidentiality of the tracker repository](https://github.com/apache/magpie/blob/main/AGENTS.md#confidentiality-of-the-tracker-repository).
