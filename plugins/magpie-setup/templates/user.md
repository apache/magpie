<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Per-user configuration for apache-magpie](#per-user-configuration-for-apache-magpie)
  - [`role_flags`](#role_flags)
  - [`environment`](#environment)
  - [`security_issue_sync`](#security_issue_sync)
  - [`release_manager`](#release_manager)
  - [`tools`](#tools)
    - [`ponymail`](#ponymail)
    - [`apache-projects`](#apache-projects)
    - [`mail_create`](#mail_create)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Per-user configuration for apache-magpie

This file holds preferences that vary per developer (GitHub handle,
local clone paths, optional tool backends). It is **not** project-specific —
those facts live in `<project-config>/project.md`. Fill in the fields that
apply to your setup; the skills skip any block that is missing or marked
`TODO`.

## `role_flags`

- `governance_member: TODO` — set to `true` if you are a member of the
  adopting project's governing body (a PMC member at the ASF; whatever
  the project's `governance.cve_allocation_gate` names elsewhere). Used
  by `security-cve-allocate` to decide whether you can submit the CVE
  allocation form directly or need to relay the request to a member.

## `environment`

- `upstream_clone: TODO` — absolute path to your local clone of the
  public `<upstream>` repo. Used by `security-issue-fix` when it
  writes changes and opens PRs. The skill validates that the clone
  has a remote pointing at your fork before proceeding.
- `upstream_fork_remote: TODO` — name of the git remote that points
  at your personal fork (e.g. `fork`, `your-github-handle`). If
  omitted, the skill uses the first non-`origin` remote that looks
  like a fork. Explicitly setting this avoids ambiguity when you
  have multiple remotes.
- `advisory_records_clone: TODO` — only when the project configures
  `advisory_records`: your working copy of the project's site
  repository; wins over `advisory_records.working_copy`.
- `advisory_records_fork: TODO` — only with `advisory_records.publish:
  pull-request`: your fork of the site repository, as `owner/name`.
  `security-issue-sync` pushes the record's branch there and opens the
  pull request from it.
- `advisory_records_fork_remote: TODO` — the remote of your site
  working copy that points at that fork (default `fork`).

## `security_issue_sync`

- `do_not_ping: []` — GitHub handles of people who are away, for now.
  `security-issue-sync` never `@`-mentions them in a nudge and never names them in its bulk state-summary email.
  Personal and temporary, so it lives here and never in committed project config.

## `release_manager`

Only if you act as release manager. Uncomment and fill in what applies;
keep the block's indentation, which the release skills parse.

```yaml
release_manager:
  # apache_id: jdoe
  # gpg_fingerprint: 0123456789ABCDEF0123456789ABCDEF01234567
```

- `apache_id` — `release-promote` looks you up in the approver roster
  with it (ASF projects only).
- `gpg_fingerprint` — the full fingerprint of your release signing key,
  which `release-keys-sync`, `release-rc-cut` and `release-promote` use.
  Never put the private key or its passphrase here.

## `tools`

### `ponymail`

- `enabled: false` — set to `true` if you have registered the
  PonyMail MCP in your Claude Code `mcpServers` block. When enabled
  and authenticated, the security skills use PonyMail as the primary
  read backend for mailing-list archive queries; Gmail remains the
  fallback for just-arrived inbound mail. PonyMail is read-only:
  drafts go to Gmail or Maildir, per `mail_create` below.
  **ASF projects:** PonyMail is a mandatory
  prerequisite (the manifest declares it `mandatory: yes`), so set
  this to `true` and complete the install in Step 9c — the
  mail-reading skills refuse to run when it is unavailable or
  unauthenticated.
- `private_lists: []` — list of private mailing-list addresses that
  PonyMail should query (e.g. `["security@<project>.apache.org"]`).
  Only used when `enabled: true`.

### `apache-projects`

- `enabled: false` — set to `true` if you have registered the
  Apache Projects MCP in your Claude Code `mcpServers` block. When
  enabled, `contributor-nomination` and the roster-resolution paths
  in the security skills read ASF rosters / people / releases
  through it (read-only, no auth). **ASF projects:** this is a
  mandatory prerequisite (the manifest declares
  `project_metadata.mandatory: true`), so set this to `true` and
  complete the install in Step 9c.

### `mail_create`

Only set this to draft differently from the project. It overrides the
project's `mail_create` in `<project-config>/project.md`, key by key, and
applies to every project on this machine.

- `backend: TODO` — `gmail` (drafts in Gmail) or `maildir` (drafts in a
  local Maildir that Thunderbird or another mail client shows; walked
  through in Step 9e).
- `drafts_path: TODO` — `maildir` only: the Drafts Maildir, e.g.
  `~/Mail/<project>/Drafts`. `<project>` resolves to each project's
  `short_name`.
- `from_address: TODO` — `maildir` only: the `From:` of your drafts.
