<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [JIRA bridge](#jira-bridge)
  - [Prerequisites](#prerequisites)
  - [Layout](#layout)
  - [Invocation](#invocation)
  - [Read subcommands](#read-subcommands)
    - [`search <JQL>`](#search-jql)
    - [`issue <KEY>`](#issue-key)
    - [`projects`](#projects)
  - [Write subcommands](#write-subcommands)
    - [`comment <KEY> --body-file <path>`](#comment-key---body-file-path)
    - [`transition <KEY> <transition-name>`](#transition-key-transition-name)
    - [`label <KEY> --add <name> --remove <name>`](#label-key---add-name---remove-name)
    - [`assign <KEY> <username>`](#assign-key-username)
    - [`field <KEY> <field-name> --value <value>` / `--value-json <json>`](#field-key-field-name---value-value----value-json-json)
    - [`attach <KEY> <file>`](#attach-key-file)
  - [People and contributor-activity reads](#people-and-contributor-activity-reads)
  - [Security tracker (`magpie-jira-tracker`)](#security-tracker-magpie-jira-tracker)
  - [Configuration](#configuration)
  - [Output contract](#output-contract)
  - [Write-path discipline](#write-path-discipline)
  - [Testing](#testing)
  - [Cross-references](#cross-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# JIRA bridge

**Capability:** contract:tracker + contract:people + contract:security-tracker + contract:body-field

**Kind:** implementation

**Vendor:** Atlassian

JIRA REST helpers for the `issue-*` skill family.
Adopters with JIRA-based issue trackers wire this in as their
tracker bridge; adopters using GitHub Issues or other trackers
contribute a parallel `tools/<tracker>/` directory.

The bridge provides both **read** and **write** subcommands.
The read-only contributor-activity queries of `contract:tracker` run in Python, in the `jira` backend of [`tools/contributor-metrics`](https://github.com/apache/magpie/blob/main/tools/contributor-metrics/README.md#backends), through this package's REST client, `jira_bridge.rest`; the profile lookup of `contract:people` is a single REST read. See [People and contributor-activity reads](#people-and-contributor-activity-reads).
The same package ships `magpie-jira-tracker`, the private-Jira backend of the [security-tracker contract](https://github.com/apache/magpie/blob/main/tools/security-tracker/contract.md), whose reads and writes go through that client too — see [Security tracker](#security-tracker-magpie-jira-tracker).
Write operations require `JIRA_API_TOKEN`, confirmed for the tracker's host, and follow the same
write-path discipline as the GitHub bridge: every mutation is
gated on explicit user confirmation in the calling skill — the
bridge only executes confirmed actions.

## Prerequisites

- **Runtime:** Python 3.14+ via `uv`, standard library only (body fields go through a vendored copy of `github-body-field`'s parser), for `jira-bridge`, `jira_bridge.rest`, `magpie-jira-tracker` and the pytest suite.
- **CLIs:** `uv`.
- **Credentials / auth:** `ISSUE_TRACKER_URL` (required) exported by the caller; write subcommands require `JIRA_API_TOKEN` confirmed for the tracker's host (`JIRA_API_HOST`, or a `host=` line in the token file), with `JIRA_AUTH_SCHEME` = `Basic` (default) or `Bearer` for ASF PATs. Anonymous-read trackers need no auth for read subcommands.
- **Network:** the configured `<issue-tracker>` JIRA host (e.g. `issues.apache.org/jira`).

## Layout

```text
tools/jira/
├── README.md          (this file)
├── pyproject.toml     (package config; the jira-bridge and magpie-jira-tracker scripts)
├── src/jira_bridge/   (the REST client, rest.py; the bridge CLI, bridge.py;
│                       the security tracker, security_tracker.py +
│                       tracker_client.py + markup.py)
└── tests/             (pytest test suite)
```

## Invocation

```bash
uv run --project tools/jira jira-bridge <subcommand> [args]
```

Standard library only, so there is nothing to install beyond `uv`.
Every request goes through `jira_bridge.rest.JiraRest`, the client the security tracker and the contributor-activity reads use, so the bridge follows the same credential rules (see [Configuration](#configuration)).

## Read subcommands

### `search <JQL>`

Run a JQL query against `<issue-tracker>` and emit matching issues
as JSON to stdout:

```bash
uv run --project tools/jira jira-bridge search \
  'project = <KEY> AND status = Open AND resolution = Unresolved'
```

Output (truncated):

```json
{
  "total": 42,
  "issues": [
    {"key": "<KEY>-9999", "title": "...", "status": "Open", "components": [...], "fixVersion": "..."},
    ...
  ]
}
```

The `--limit <N>` flag caps the result count (default: 50).

### `issue <KEY>`

Fetch a single issue's full state (body, comments, attachments
list, labels, fixVersion, etc.) as JSON:

```bash
uv run --project tools/jira jira-bridge issue <KEY>-9999
```

Output is the JIRA REST `/rest/api/2/issue/<KEY>` response,
shaped for skill consumption.

### `projects`

List the JIRA projects available at the configured
`<issue-tracker>` URL. Useful during initial adoption to confirm
the project key is correct.

```bash
uv run --project tools/jira jira-bridge projects
```

## Write subcommands

All write subcommands require `JIRA_API_TOKEN` to be set and
follow the write-path discipline described below.

### `comment <KEY> --body-file <path>`

Post a comment on an issue. The comment body is read from a file
to avoid shell-quoting issues:

```bash
uv run --project tools/jira jira-bridge comment FOO-9999 --body-file /tmp/comment.txt
```

Output:

```json
{"ok": true, "key": "FOO-9999", "commentId": "12345"}
```

### `transition <KEY> <transition-name>`

Move an issue to a new workflow state. The transition name is
resolved case-insensitively against the issue's available
transitions:

```bash
uv run --project tools/jira jira-bridge transition FOO-9999 "Resolve Issue"
```

Output:

```json
{"ok": true, "key": "FOO-9999", "transition": "Resolve Issue", "transitionId": "21"}
```

If the transition name does not match any available transition,
the command exits with an error listing the valid names.

### `label <KEY> --add <name> --remove <name>`

Toggle labels on an issue. Both `--add` and `--remove` can be
specified multiple times in a single call:

```bash
uv run --project tools/jira jira-bridge label FOO-9999 --add security --remove needs-triage
```

Output:

```json
{"ok": true, "key": "FOO-9999", "added": ["security"], "removed": ["needs-triage"]}
```

Uses JIRA's atomic `update` API — no read-modify-write race.

### `assign <KEY> <username>`

Set the assignee on an issue. Data Center only — Cloud uses
`accountId`, which is not currently supported:

```bash
uv run --project tools/jira jira-bridge assign FOO-9999 jdoe
```

Output:

```json
{"ok": true, "key": "FOO-9999", "assignee": "jdoe"}
```

### `field <KEY> <field-name> --value <value>` / `--value-json <json>`

Edit a single field (including custom fields) on an issue.
Use `--value` for plain string/number values. Use `--value-json`
for structured values (priority, version, single-select, user
picker, etc.):

```bash
# String value
uv run --project tools/jira jira-bridge field FOO-9999 customfield_10100 --value "high"

# Structured value (e.g. priority)
uv run --project tools/jira jira-bridge field FOO-9999 priority --value-json '{"name":"High"}'

# Array value (e.g. fixVersions)
uv run --project tools/jira jira-bridge field FOO-9999 fixVersions --value-json '[{"name":"1.2.3"}]'
```

Output:

```json
{"ok": true, "key": "FOO-9999", "field": "priority", "value": {"name": "High"}}
```

### `attach <KEY> <file>`

Attach a file to an issue:

```bash
uv run --project tools/jira jira-bridge attach FOO-9999 /tmp/report.txt
```

Output:

```json
{"ok": true, "key": "FOO-9999", "attachments": [{"id": "99", "filename": "report.txt"}]}
```

## People and contributor-activity reads

The read-only activity queries of [`contract:tracker`](https://github.com/apache/magpie/blob/main/tools/tracker/README.md) and the profile lookup of [`contract:people`](https://github.com/apache/magpie/blob/main/tools/people/README.md), against the same Jira Data Center REST API v2 the bridge uses and with the same configuration (`ISSUE_TRACKER_URL`, `ISSUE_TRACKER_PROJECT`, `JIRA_API_TOKEN`, `JIRA_AUTH_SCHEME`).
The per-person streams are implemented by the `jira` backend of [`tools/contributor-metrics`](https://github.com/apache/magpie/blob/main/tools/contributor-metrics/README.md#backends) over `jira_bridge.rest`; the others are plain REST reads a skill makes.

`jira_bridge.rest` treats the token as the user's personal credential and the URL as project configuration, which anyone with write access can commit:

- the URL must be `https://` (`http://` only for `localhost`, `127.0.0.1` or `::1`);
- the token is sent only to the host the user confirmed for it — `JIRA_API_HOST`, or a `host=` line beside a `token=` line in `~/.config/apache-magpie/jira-token` — and only on requests to that host; for any other host it is withheld, reads go out anonymously, and the caller is told why;
- redirects are refused, so the token never follows one;
- the token never appears in an error message.
`<user>` is the person's Jira username, validated against `[A-Za-z0-9._@+-]{1,255}` before it reaches a query.

| Verb | Jira resolution |
|---|---|
| tracker `list_filed(<user>, since, end)` | `GET /rest/api/2/search` with JQL `project = "<KEY>" AND reporter = "<user>" AND created >= "<since>" AND created <= "<end> 23:59"` |
| tracker `list_triaged(<user>, since, end)` | `GET /rest/api/2/search?expand=changelog&fields=comment,…` over `project = "<KEY>" AND updated >= "<since>" AND created <= "<end> 23:59"`; an issue the user did not report counts when its changelog shows the user changing `status`, `labels`, `component`, `priority`, `assignee`, `resolution` or `Fix Version`, or the user commented, inside the window — dated by the first such action |
| tracker `list_commented(<user>, since, end)` | the same search; an issue counts when the user commented inside the window, dated by the first such comment |
| tracker `list_created(since, until)` | `project = "<KEY>" AND created >= "<since>" AND created <= "<until> 23:59"`; `author_first_time` from one `reporter = "<author>" AND created < "<created>"` count per author |
| tracker `first_reply(<KEY-N>)` | `GET /rest/api/2/issue/<KEY-N>/comment`, the first comment by a rostered maintainer (Jira has no author-association signal) |
| people `get_profile(<user>)` | `GET /rest/api/2/user?username=<user>` → `displayName`; a 404 means the account does not exist. Organisation, website and linked accounts are not exposed: `null`. |
| people `list_collaborators`, `add_team_member` | not provided — Jira has no repository collaborators or forge teams (`NotApplicable`) |
| tracker `get_release(<KEY-N>)` | first `fixVersions` entry on `GET /rest/api/2/issue/<KEY-N>` → `{name, state}` or `null` (when an issue carries multiple `fixVersions`, callers that need all of them read `fix_versions` from `view`) |
| tracker `list_releases()` | `GET /rest/api/2/project/<KEY>/versions` → `{name, state}` (`released` / `archived` → `closed`, else `open`) |
| tracker `list_unassigned_issues()` | `GET /rest/api/2/search` with JQL `project = "<KEY>" AND resolution = Unresolved AND fixVersion is EMPTY` |
| tracker `assign_release(<KEY-N>, <version>)` | `jira-bridge field <KEY-N> fixVersions --value-json '[{"name":"<version>"}]'` (refuse if already assigned or version missing/closed) |

Jira has no pull requests: authored changes and reviews come from the project's code host through `contract:change-request`.
Comment bodies are read inside the backend to find pushback candidates and never leave it.

## Security tracker (`magpie-jira-tracker`)

The `jira` backend of the [security-tracker contract](https://github.com/apache/magpie/blob/main/tools/security-tracker/contract.md): a project's security trackers in a **private Jira project** whose issues carry an issue-security level.
It exposes the same subcommands and JSON as the [`local-files` backend](../local-tracker/README.md), and skills reach it through vetted operations, never directly
([mapping](https://github.com/apache/magpie/blob/main/tools/security-tracker/contract.md#from-skill-commands-to-vetted-operations)).

```bash
uv run --project <framework>/tools/jira magpie-jira-tracker --url <url> --project <KEY> --security-level <level> <op> [args…]
```

**Why the level is mandatory.** Jira projects are often browsable by any logged-in user; the issue-security level is what makes a tracker private.
`create` always sets the configured level and refuses to run without one.
Before every write on an existing issue (`edit`, `field-set`, `comment`, `close`, `reopen`, `rollup-*`, `attach`) the backend reads the issue's `security` field and refuses with exit `4` unless it is exactly the configured level, before sending any content: a scheme can define levels open to every logged-in user.
It never sets a level on an existing issue itself: an issue without one may already have been exposed, and a human decides what to do.

**Credentials are `jira_bridge.rest`'s.** Every request goes through `JiraRest.send`, so the token comes from `JIRA_API_TOKEN` or the token file
`~/.config/apache-magpie/jira-token`, is bound to a host the user confirmed (`JIRA_API_HOST` or a `host=` line), is sent only to that host over https,
follows no redirect, and is never printed.
When the token is withheld — no confirmed host, or a different one — every write is refused (exit `4`) rather than sent anonymously; reads go out anonymously.
`JIRA_AUTH_SCHEME` (`Basic` default, `Bearer` for Data Center PATs) and `JIRA_USER` (pairs a raw token for `Basic`) work as for the bridge.

| Flag | Environment | `project.md` key | Meaning |
|---|---|---|---|
| `--url` | `ISSUE_TRACKER_URL` | `tracker.jira.url` | Jira base URL. |
| `--project` | `SECURITY_TRACKER_PROJECT` | `tracker.jira.project` | Key of the private project. Deliberately separate from `ISSUE_TRACKER_PROJECT`, which names the public tracker; an ID from another project is a usage error. |
| `--security-level` | `SECURITY_TRACKER_SECURITY_LEVEL` | `tracker.jira.security_level` | The level `create` sets. Required for `create`. |
| `--issue-type` | `SECURITY_TRACKER_ISSUE_TYPE` | `tracker.jira.issue_type` | Default `Bug`. |
| `--deployment {server,cloud}` | `JIRA_DEPLOYMENT` | `tracker.jira.deployment` | Cloud uses the search endpoint `/search/jql` and account-ID assignees. When given, it wins over `JIRA_DEPLOYMENT` and `--jira-cloud`; vetted-ops always passes it. |
| `--jira-cloud` | `JIRA_DEPLOYMENT=cloud` | — | Compatibility alias for `--deployment cloud`. |
| `--rollup-author` (repeatable) | `SECURITY_TRACKER_ROLLUP_AUTHORS` (comma-separated) | — | Users whose status-rollup comment counts, beside the authenticated user. Any flag, even an empty `--rollup-author=`, replaces the environment variable. vetted-ops always passes the policy's `jira_rollup_authors` this way. |

Under vetted-ops the URL, project and level are pinned by the policy's `[tracker]` table, not by the caller.

| Operation | Jira mapping |
|---|---|
| IDs | `FOOSEC-12`, or a bare `12` expanded with the project key. |
| `view` | `closed` when resolved or the status category is *Done*; `milestone` is the first fix version and `fix_versions` lists all of them; adds `security_level` and `warnings` (one when the issue has no level). |
| `list` | JQL `project = KEY`, the same open / closed rule as `view` (resolution or *Done* category), one `labels = "L"` per label, `text ~ "…"` for `--search`, `fixVersion = "V"` for `--fix-version`, `level = "<security level>"` for `--restricted`, newest first. |
| `labels` | Distinct labels across the project (at most 5000 issues scanned). |
| `create` / `edit` | `summary`, `description`, `labels`, `issuetype`, `security`; labels via `update.labels`, milestone via `fixVersions`, one assignee. |
| `comment` | `--author` is echoed but Jira records the authenticated user. |
| `link` | `POST /issue/KEY/remotelink` with `globalId = url=<url>`, so adding the same URL again updates the link; the URL must be `https`. |
| `close` / `reopen` | A transition into (or out of) the *Done* category; `close` sets `Fixed` or `Won't Fix` and retries without a resolution when the screen rejects one. |
| `attach` | Multipart upload; `--name` reduced to a base name. |
| `body` | The description with its field headings as `### <Heading>` and `h4.`–`h6.` as `####`–`######`, raw (not JSON), for `generate-cve-json --stdin`: the same fields `field-get` reads. |
| `pending` / `publish` | No-ops: Jira writes are immediate. |
| `doctor` | URL, project, confirmed token, configured level, `/myself`, project reachability, and whether the level exists (403/404 on the listing reports *unverified*). |

**Storage.** Body fields are `h3. <Heading>` wiki-markup sections of the description (markdown `###` sections are read too), read and written through a byte-identical copy of [`github-body-field`](https://github.com/apache/magpie/blob/main/tools/github-body-field/README.md)'s parser (`body_field_format.py`, kept exact by a test), so they follow the [body-field contract](https://github.com/apache/magpie/blob/main/tools/body-field-contract/contract.md):
every column-0 `###` line ends a field, code block or not, a heading inside a closed code block is never a field, and a `{code}` / `{noformat}` macro opened mid-line before field headings is refused as ambiguous.
A wiki heading of level 1 to 3 outside closed blocks reads as `### <Heading>`; closed blocks are CommonMark fence pairs and `{code}` / `{code:…}` / `{noformat}` blocks opened at the start of a line and closed on the bare macro, and a block left open marks nothing.
`create` and `edit` escape every `###` line inside a closed block with a leading `\`, so quoted text never becomes a field copy. Names match with case and inner whitespace ignored; `field-get` and `field-set` exit `4` on a duplicate or disputed field, and `field-set` on a value that would add, hide or move a field heading.
The status rollup is one comment opening with the invisible anchor `{anchor:magpie-status-rollup-v1}`, entries `*YYYY-MM-DD · @user · Action*` separated by `----`, oldest first;
`rollup-amend-latest` exits `4` when the latest action differs. Neither rollup command prints the rollup text.
A comment carrying the anchor counts as the rollup only when its author is the authenticated user or one of the `--rollup-author` users (`SECURITY_TRACKER_ROLLUP_AUTHORS`, comma-separated; the vetted-ops policy's `jira_rollup_authors`), matched on the server `name` / `key` or the cloud `accountId`.
Any other anchored comment is left alone. When it is the only one, both commands exit `4` naming its author rather than start a second rollup beside it; add the author with `--rollup-author` or remove the comment. When an accepted rollup exists too, `rollup-append` extends that one and lists the other authors in `ignored_rollup_authors`.

## Configuration

The bridge reads its configuration from the environment:

| Variable | Notes |
|---|---|
| `ISSUE_TRACKER_URL` | required; must be `https://` (`http://` only for `localhost`, `127.0.0.1` or `::1`); e.g. `https://issues.apache.org/jira` |
| `ISSUE_TRACKER_PROJECT` | project key (e.g. `FOO`) |
| `JIRA_API_TOKEN` | required for write subcommands (or `token=` in `~/.config/apache-magpie/jira-token`) — see auth notes below |
| `JIRA_API_HOST` | the host the token is confirmed for (or `host=` in the token file); without a match the token is withheld |
| `JIRA_AUTH_SCHEME` | `Basic` (default) or `Bearer` — see auth notes below |
| `JIRA_USER` | with `Basic` and a raw (not base64 `user:secret`) token, the bridge encodes `user:token` |

The caller is responsible for exporting these (a skill resolves them
from [`<project-config>/issue-tracker-config.md`](https://github.com/apache/magpie/blob/main/plugins/magpie-setup/templates/issue-tracker-config.md)
and passes them in the environment). Direct file-fallback inside the
bridge is a possible future enhancement — it is **not** implemented
today; the bridge exits if `ISSUE_TRACKER_URL` is unset.

The bridge applies `jira_bridge.rest`'s rules before any request:

- anything but `https://` (or `http://` to a loopback host, for tests and local instances), or a URL carrying credentials, exits `2`, so the token only ever goes to a server whose certificate is verified;
- the token is sent only to the host the user confirmed for it; for any other host it is withheld, reads go out anonymously with a note on stderr, and writes exit `2`;
- redirects are never followed, since the `Authorization` header would otherwise follow the redirect to its target; a `3xx` response exits `3` naming the target, so fix the configured URL instead.

For anonymous-read trackers, no auth is required for read subcommands.
Write subcommands always require a confirmed `JIRA_API_TOKEN` and exit `2` without one.

**Authentication:** This bridge targets JIRA Data Center (DC),
specifically ASF JIRA at `issues.apache.org/jira`. Cloud is not
currently supported (`assign` uses DC `name`, not Cloud
`accountId`).

- **Basic auth (default):** set `JIRA_API_TOKEN` to the
  base64-encoded `username:password` or `username:pat` string,
  or to the raw secret with `JIRA_USER` set.
- **Bearer auth (ASF PATs):** set `JIRA_AUTH_SCHEME=Bearer` and
  `JIRA_API_TOKEN` to the raw PAT string. ASF JIRA DC PATs use
  `Authorization: Bearer <pat>`.

## Output contract

Every subcommand emits JSON to stdout on success, or a non-zero
exit code with a human-readable error to stderr on failure:
`2` for a usage or configuration error (including a withheld token on a write),
`3` for an HTTP error, an unreachable host or a refused redirect.

Write subcommands return `{"ok": true, "key": "<KEY>", ...}` with
operation-specific fields as documented per subcommand above.

The output schema is documented per subcommand above. Skills
parse the JSON via standard JSON tooling — no special envelope,
no wrapper.

## Write-path discipline

The bridge executes mutations but does **not** decide whether to
mutate. Every write operation is gated on **explicit user
confirmation** in the calling skill — the bridge only executes
confirmed actions.

This mirrors the GitHub bridge's write-path discipline (see
[`tools/github/operations.md`](https://github.com/apache/magpie/blob/main/tools/github/operations.md)): skills
surface the proposed action to the maintainer, wait for
confirmation, then call the bridge to execute.

## Testing

The bridge tests (`test_bridge_read.py`, `test_bridge_write.py`) run `jira-bridge` as a subprocess against a mock HTTP server on `127.0.0.1`, so they cover the real request path: URL checks, the confirmed-host rule and redirect refusal.
The other tests (`test_rest.py`, `test_security_tracker.py`, `test_markup.py`) need no network: `JiraRest` takes a fake opener, and the security tracker a fake transport.

```bash
cd tools/jira
uv run pytest
```

## Cross-references

- [`issue-triage`](https://github.com/apache/magpie/blob/main/plugins/magpie-issue/skills/triage/SKILL.md) —
  primary consumer (selector resolution + per-issue fetch).
- [`issue-reassess`](https://github.com/apache/magpie/blob/main/plugins/magpie-issue/skills/reassess/SKILL.md) —
  campaign-level consumer (pool fetch).
- [`security-issue-sync`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-sync/SKILL.md) —
  write-path consumer (label, transition, comment, field updates).
- [`security-issue-invalidate`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-invalidate/SKILL.md) —
  write-path consumer (close with label + comment).
- [`tools/github/operations.md`](https://github.com/apache/magpie/blob/main/tools/github/operations.md) —
  write-path discipline reference.
- [`<project-config>/issue-tracker-config.md`](https://github.com/apache/magpie/blob/main/plugins/magpie-setup/templates/issue-tracker-config.md) —
  the adopter's tracker URL + project key.
