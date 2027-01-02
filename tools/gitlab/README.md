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
  - [Usage](#usage)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# GitLab bridge

**Capability:** contract:tracker + contract:source-control + contract:change-request

**Coverage:** `partial`

**Kind:** implementation

**Vendor:** GitLab

Client for the GitLab REST API v4 and the repository GraphQL API.

This bridge implements a `partial` foundation for repository metadata context
under `contract:source-control`, issue listing, fetching and writes (`create`,
`edit`, `label`, `comment`, `close`) under `contract:tracker`, and merge
request discovery, status, diffs, commits, discussions, CI pipeline status, and
authored-commit activity under `contract:change-request`.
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

List commits authored by a GitLab username on the default branch:

```bash
uv run --project tools/gitlab magpie-gitlab commit list-authored <project> <username>
```

The command returns a JSON object with `items` and `capped`.
`items` contains the newest commits whose GraphQL `Commit.author.username` matches the full username, ignoring case.
The default limit is 30 matches. Use `--limit N` to request a different positive number.

The search scans at most 10 pages of 100 commits each, even with `--limit`.
`capped` is `true` only when more history remains after the last allowed page
and the search found fewer matches than requested.
For example, `{"items": [], "capped": true}` means older commits may still match.
An empty repository returns `{"items": [], "capped": false}`.

This operation uses GitLab's experimental
[repository `commits` GraphQL field](https://docs.gitlab.com/api/graphql/reference/#repository),
which was introduced in GitLab 18.4. `change_id` is `null` because the
[GraphQL `Commit` type](https://docs.gitlab.com/api/graphql/reference/#commit)
does not expose a merge-request association. `signed_off_by` is `true` only
when the commit's trailing `Signed-off-by:` trailer matches both the commit
author name and email.
