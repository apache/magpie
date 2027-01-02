<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**

- [GitLab bridge](#gitlab-bridge)
  - [Prerequisites](#prerequisites)
  - [Configuration](#configuration)
    - [Self-managed instances](#self-managed-instances)
  - [Operations](#operations)
  - [Authored merge requests](#authored-merge-requests)
  - [Usage](#usage)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# GitLab bridge

**Capability:** contract:tracker + contract:source-control + contract:change-request

**Coverage:** `partial`

**Kind:** implementation

**Vendor:** GitLab

Client for the GitLab REST API v4.

This bridge implements a `partial` foundation for repository metadata context
under `contract:source-control`, issue listing, fetching and writes (`create`,
`edit`, `label`, `comment`, `close`) under `contract:tracker`, and merge
request discovery, status, diffs, commits, discussions, and CI pipeline status under
`contract:change-request`.
Partial adapters may implement named contract verbs, but they do not satisfy
the complete contract and must not be advertised as complete/selectable backends.
Write operations for issues require explicit `--yes` confirmation and an
authenticated token; merge request writes and source-control writes remain out
of scope until follow-up PRs land.

## Prerequisites

- **Runtime:** Python 3.14+ via `uv`.
- **CLIs:** `uv`.
- **Credentials / auth:** `GITLAB_TOKEN` (Personal Access Token, OAuth Bearer token)
  or `CI_JOB_TOKEN` with API access. Tokens are optional for unauthenticated reads
  on public projects.
- **Auth scheme override:** `GITLAB_AUTH_SCHEME` (`PrivateToken`, `Bearer`, `JobToken`)
  can be set to override header selection explicitly.
- **Network:** Access to the configured GitLab instance.
  `GITLAB_INSTANCE_URL` names it and is required with `GITLAB_TOKEN`.
  It defaults to `CI_SERVER_URL` when the token is `CI_JOB_TOKEN`, and to `https://gitlab.com` without a token.

## Configuration

Set `GITLAB_TOKEN` and the instance it belongs to in your environment:

```bash
export GITLAB_TOKEN="glpat-..."
export GITLAB_INSTANCE_URL="https://gitlab.com"
```

With `GITLAB_TOKEN` but no `GITLAB_INSTANCE_URL`, the command stops with an error.

For self-hosted instances (e.g. Debian Salsa, GNOME):

```bash
export GITLAB_INSTANCE_URL="https://salsa.debian.org"
```

To explicitly force an authentication scheme (e.g. OAuth Bearer token vs Private Token):

```bash
export GITLAB_AUTH_SCHEME="Bearer"
```

### Self-managed instances

- **CI jobs:** with `CI_JOB_TOKEN`, the bridge uses `CI_SERVER_URL`, which GitLab sets in every job, so `GITLAB_INSTANCE_URL` is not needed.
  When neither is set, the command stops with an error.
  `GITLAB_TOKEN` needs `GITLAB_INSTANCE_URL` in CI jobs too.
- **Version:** `mr diff` needs GitLab 15.7 or later, because it uses the [merge request `/diffs` endpoint](https://docs.gitlab.com/api/merge_requests/#list-merge-request-diffs).
  Older versions do not have the endpoint, and the command fails with `HTTP 404: Not Found`.
- **Private CA:** if an internal CA signed the instance certificate, requests fail with `CERTIFICATE_VERIFY_FAILED`.
  Set `SSL_CERT_FILE` to a PEM bundle that contains the public root certificates and the internal CA certificate.
  The bundle replaces the default certificates, and `uv` also uses it when it downloads packages:

  ```bash
  export SSL_CERT_FILE="/path/to/ca-bundle.pem"
  ```

- **Sandbox:** under the [secure agent setup](../../docs/setup/secure-agent-setup.md#the-frameworks-own-claudesettingsjson), add the instance host to `sandbox.network.allowedDomains` in `.claude/settings.local.json`.
  Neither `gitlab.com` nor your own host is on the default list.

## Operations

See [tool.md](tool.md) for the full operations catalogue and contract mapping.

## Authored merge requests

Count merge requests by one author that landed in December, including any opened in November.

```bash
uv run --project tools/gitlab magpie-gitlab mr list-authored <project> \
  --person alice --since 2026-12-01 --end 2026-12-31 --state landed --count-only
```

Omit `--person` to include all authors. Both bounds are inclusive.
Use `YYYY-MM-DD` for whole UTC days or ISO 8601 timestamps with a time zone for exact instants.
The [project merge requests API](https://docs.gitlab.com/api/merge_requests/#list-project-merge-requests)
filters by creation time for `--state any` (the default) and by merge time for `--state landed`.
Later edits have no effect on either window.

The result includes `total`, `capped` and, unless you pass `--count-only`, a list of `items`.
Each [change reference](../change-request/README.md#contributor-activity-queries-read-only) uses the project IID as `id` and the author's username as `author`.
GitLab supplies no first-contribution flag, so `author_first_time` is `null`.
An MR merged or closed after `--end` appears as `open` with `landed_at` set to `null` in a creation window.

By default the command reads up to 10 pages. Pass `--limit N` to read up to N matching MRs instead.
When either cap cuts the search short, `capped` is `true` and `total` is a lower bound.

## Usage

Read the [change-request status](../change-request/README.md#statusid-to-state-checks-mergeable) of a merge request.

```bash
uv run --project tools/gitlab magpie-gitlab mr status <project> <mr_iid>
```

For open MRs the command consults [GitLab approvals](https://docs.gitlab.com/api/merge_request_approvals/).
It reports `approved` when approval requirements are met and at least one reviewer has approved.
A request for changes takes precedence.

This example shows an open MR with a running pipeline while GitLab checks for conflicts.

```json
{"state": "open", "checks": "pending", "mergeable": "unknown"}
```

List open issues for a project:

```bash
uv run --project tools/gitlab magpie-gitlab issue list <project>
```

List open merge requests that have both the `bug` and `needs review` labels and name `alice` as a reviewer.
The most recently updated matches come first.

```bash
uv run --project tools/gitlab magpie-gitlab mr list <project> \
  --reviewer alice --labels "bug,needs review" --limit 10
```

Add `--author bob --age-days 14 --stale-days 7` to find Bob's MRs opened at least two weeks ago and last updated at least a week ago.
Use `--created-before` or `--updated-before` for fixed cutoffs.
See [Options and flags](tool.md#options-and-flags) for the accepted values.

Get a merge request diff:

```bash
uv run --project tools/gitlab magpie-gitlab mr diff <project> <mr_iid>
```

List merge request discussions:

```bash
uv run --project tools/gitlab magpie-gitlab mr discussions <project> <mr_iid>
```

Add `--normalized` for the [`get_discussion(id)` result](../change-request/README.md#get_discussionid-to-discussion).
It includes comments, approval and change-request events, participants and the number of unresolved threads.
Counts cover only the discussions fetched, so `--limit` and the page cap can give partial results.

```bash
uv run --project tools/gitlab magpie-gitlab mr discussions <project> <mr_iid> --normalized
```

For the same result offline without credentials, combine one merge request's
[GitLab discussion pages](https://docs.gitlab.com/api/discussions/#list-all-merge-request-discussion-items)
into one JSON array and pass it on standard input.

```bash
uv run --project tools/gitlab magpie-gitlab mr normalize-discussions < discussions.json
```
