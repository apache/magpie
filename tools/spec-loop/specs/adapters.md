<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Adapters (Gmail / PonyMail / Jira / GitHub / GitLab / Bitbucket / Forgejo / Discourse / mail-source / SourceHut / maildir / VCS / Fossil / change-request / chat / typed-decision)
status: experimental
kind: feature
mode: infra
source: >
  MISSION.md § Rationale ("ASF integrations live behind clean
  configuration boundaries; non-ASF adopters swap them") and § Technical
  scope (extensible adapter layer). Implemented in tools/gmail/,
  tools/ponymail/, tools/jira/, tools/github/, tools/bitbucket/, tools/mail-source/,
  tools/sourcehut/, tools/maildir/, tools/vcs/, tools/change-request/,
  tools/asf-svn/, tools/mail-archive/, tools/mail-archive-github-discussions/, tools/mail-patch/,
  tools/jira-patch/, tools/forwarder-relay/, tools/github-body-field/,
  tools/github-rollup/, tools/gitlab/, tools/chat/, tools/chat-slack/,
  tools/chat-discord/, tools/forgejo/, tools/discourse/, tools/fossil/, tools/asf-nexus/, tools/typed-decision/,
  tools/asf-security-dash/, tools/report-store/.
acceptance:
  - Project-specific integrations live behind adapter modules, not
    hardcoded into skills.
  - A non-ASF adopter can swap an adapter (e.g. private GitHub repo for
    private mailing list) with config substitution, not skill edits.
  - Mail-reading adapters route fetched content through the privacy
    redactor before any LLM read.
---

# Adapters (Gmail / PonyMail / Jira / GitHub / GitLab / Bitbucket / Forgejo / Discourse / SourceHut / maildir / VCS / Fossil / change-request / chat / typed-decision)

## What it does

Isolates the systems a project already uses behind adapter modules so the
skills stay project-agnostic. The same skill executes against an ASF
project's private mailing list or a non-ASF project's private GitHub repo
by swapping the adapter, not the skill.

## Where it lives

- `tools/gmail/` — private-mail read/draft (drafts to the outbox; never
  sends). Skills draft through the `gmail-plaintext` MCP server's
  `check_auth` / `create_draft` tools, which run outside the sandbox, never
  by shelling out to `oauth-draft-create` or probing the token file: the
  OAuth token under `~/.config/apache-magpie/` is not readable from
  sandboxed Bash, and sandbox-lint refuses an `allowRead` grant for it
  (#1681). A draft threads on the inbound message one of three ways
  (`tools/gmail/threading.md`): attached to its Gmail `thread_id`, with
  `In-Reply-To` / `References` derived from the thread's last message
  (a parent with no `References` but a single-id `In-Reply-To` passes that
  id on, so the thread root stays first in the chain, #2316);
  header-threaded by an explicit `in_reply_to` / `references`
  (`--in-reply-to` / `--references` on `oauth-draft-create`) when the
  message is not in the user's Gmail but its `Message-ID` is known from
  PonyMail or the tracker's recorded root; or, failing both, matched by
  subject. Explicit IDs must each be one `local@domain` token (angle
  brackets optional, whitespace and CR / LF refused, so no header
  injection), `References` defaults to `in_reply_to` alone and has it
  appended when the chain omits it, explicit headers win over a
  `thread_id`'s (the thread is then not read), and `no_reply_headers`
  with `in_reply_to` is refused (#2051). The security import, sync and
  invalidate reply steps pass the PonyMail / recorded `Message-ID` when no
  Gmail thread exists.
  The `oauth-draft-*` commands run from the installed `magpie-security-tools` plugin (`~/.claude/magpie/security-tools/gmail/oauth-draft`), never from `<framework>`, which sandboxed commands can write; the docs add no sandbox exclusion for them (#3394).
  The MCP server's `setup_credentials` accepts `client_secrets_path`, like
  every `credentials_path`, only as a `.json` file directly in
  `~/.config/apache-magpie/` (or `$GMAIL_OAUTH_CREDENTIALS`' directory),
  never through a symlink, and only when it names Google's own OAuth auth
  and token endpoints, since the consent flow sends the client secret to its
  `token_uri` (#2693).
- `tools/maildir/` — private-mail drafting to a local Maildir spool
  (`maildir-draft-create`, plus the read-only `maildir-draft-find` for the
  existing-draft check); an offline alternative to Gmail, selected per
  project with a per-person override.
  `maildir-draft-find` lists every matching message in the Drafts Maildir except those with the `T` (trashed) flag,
  including drafts saved without the `D` flag (Thunderbird, mutt);
  its `draft_flag` field says whether `D` is set (#3034).
  The subject it matches on is decoded from its RFC 2047 encoded words, as `maildir`'s archive reader decodes it (#3549).
  It is also the vendor home for the
  local-files `contract:mail-source` backend: `maildir-source-threads`,
  `maildir-source-read` and `maildir-source-thread-url` read a static
  mbox / Maildir / `.eml` directory — forensics, air-gapped triage and
  compliance exports — with no credentials and no network.
  A part declared `Content-Disposition: attachment` is not the message body even without a filename,
  unless the message has no other text, and an empty text part does not hide a later one of the same type (#3119).
- `tools/ponymail/` — public mailing-list archive search.
  An explicit date range is written `dfr=yyyy-mm-dd|dto=yyyy-mm-dd`: with a
  space the search reports 0 hits and no error (#1980).
  Its one local
  write, `save_attachments` (`ponymail-mcp` 1.3.0+), downloads a report's
  attachments into a `PONYMAIL_ATTACHMENT_DIRS` root that the agent can
  read but not write (the secure setup's `Edit(~/.cache/ponymail-attachments/**)`
  deny), never returning the bytes, and decrypts a password-protected ZIP
  when given the password from the report.
  The login uses a throwaway browser profile, so when a skill asks the user
  to log in and no `~/.ponymail-mcp/browser-profile/` exists, it adds a
  one-line tip, once per session, offering the MCP's opt-in
  `PONYMAIL_BROWSER_PROFILE=persistent` kept profile (#1782).
  Before enabling it the skill warns that the profile saves only the
  password, that 2FA is still asked on every login, and that a logged-in
  session reads the allowed private lists until it expires or the user logs
  out.
- `tools/mail-archive/` — Markdown contract spec for `contract:mail-archive`,
  the *public*-archive seam (`search_thread_url`, `fetch_thread_by_url`,
  `list_recent_threads`, `resolve_advisory_announcement_url`,
  `publication_signal_url`; the ASF default backend is PonyMail). It is not a
  local-archive reader — a static mbox / Maildir / `.eml` export is
  `tools/maildir/` above, under `contract:mail-source`.
- `tools/mail-archive-github-discussions/` — standalone `magpie-github-discussions`
  CLI implementing all five `mail-archive` verbs for public GitHub.com
  repository or category channels through fixed read-only `gh` GraphQL queries.
  It preserves gh's credential selection, fixes the host to GitHub.com and
  disables child-process prompts, update checks, telemetry and HTTP debug logs.
  Standalone child gh processes inherit the caller's sandbox; secure-agent reads
  use five fixed vetted operations running the adapter shipped beside the installed
  dispatcher, with upstream and optional category bound to policy and no CLI passthrough.
  Thread reads paginate comments and replies independently, preserve reply
  parents and Markdown, normalize timestamps to UTC, and sort by creation time.
  Recent-thread scans count the root and all comments/replies, filter and order
  by actual message creation time rather than edit/activity timestamps.
  Their lower bound accepts ISO dates/timestamps or positive whole hours, days
  and weeks (`24h`, `7d`, `2w`), resolved once against the UTC clock before scanning.
  Advisory resolution scans root titles in the configured channel for an exact
  CVE/GHSA announcement subject; it returns a candidate only and fails on ambiguity.
  Public visibility is checked before content reads and on subsequent responses.
  Request/message budgets, response validation and pagination checks fail rather
  than return truncated results; diagnostics exclude bodies and raw API errors.
- `tools/jira/` — issue-tracker adapter for projects on Jira.
  Its `jira-bridge` CLI goes through the shared `jira_bridge.rest` client:
  it refuses a non-HTTPS base URL, sends the token only to its confirmed
  host, and does not follow redirects (#1862).
  Since #2489 the bridge is a stdlib Python CLI run as
  `uv run --project tools/jira jira-bridge` (the Groovy `bridge.groovy` is
  gone, and nothing in the framework needs a JVM); it keeps the former
  subcommands, flags, JSON output and exit codes (`2` usage or
  configuration, `3` HTTP, network or a refused redirect).
  The confirmed host is `JIRA_API_HOST` or a `host=` line in the token file;
  for any other host the token is withheld, reads go out anonymously and
  writes exit `2`.
  Its tests drive the CLI against a local mock Jira
  (`tools/jira/tests/_mock_jira.py`) instead of skipping without `groovy`.
- `tools/security-tracker/` — Markdown contract spec for
  `contract:security-tracker`: the operations the `security-*` skills perform
  on `<tracker>` (view, list, labels, field get/set, create, edit, comment,
  close/reopen, rollup append/amend-latest, attach, pending, publish, doctor),
  fixed JSON outputs and exit codes (`3` not found, `4` refused), a
  confidentiality guard every backend applies before writing, and a publish
  step for working-copy backends. `tracker.platform` selects the backend:
  `github` (default, the existing recipes), `local-files`, or `jira`.
  Skills switch through the shared `tracker-backend` block, a pointer that
  sends any other backend to the `tracker-backend-detail` block in the
  skill's sibling `tracker-backend.md`, which maps each
  tracker `gh` command to a vetted operation; `tools/vetted-ops/` translates
  those operations for the backend its `[tracker]` policy names (fixed program,
  policy-pinned target, bodies on stdin) and refuses by name the ones with no
  counterpart (boards, milestone administration, roster, `rollup-fold`).
- `tools/asf-security-dash/` (`magpie-asf-security-dash`) — stdlib-only,
  read-only bridge to the ASF Security dashboard (`dash.security.apache.org`),
  declared `contract:security-tracker` with `**Coverage:** partial`: it is not a
  `tracker.platform` value. `cases --pmc P` lists a PMC's open cases keyed by the
  reporting email's `Message-ID`; `reconcile --pmc P --tracker FILE` pairs them
  with tracker issues (by `Message-ID`, else a shared CVE) and lists each
  disagreement with who fixes it (`tracker`, `import`, `review`,
  `dashboard-triage`, `asf-security`). Entries of the security team's
  multi-thread labels (`glasswing` / `non-fwd` states) are skipped; the API does
  not mark its catch-all labels (`aaa-*` / `zzz-*`), which it lists as untriaged
  cases, so an untriaged untracked case is `review`, never `import`. The bridge
  reads no `tag`: it is the security team's internal name and not part of the
  API (apache/security-dash#62). Auth is the ASF OAuth session cookie from
  `~/.config/apache-magpie/asf-security-dash/session.json`, sent only to the
  dashboard's origin with GET and no redirects followed; `--input` reads API
  output saved from a signed-in browser instead. `security-issue-sync`'s
  dashboard mode drives it and never drafts a reporter reply for a decision the
  dashboard's own triage form will email.
- `tools/local-tracker/` (`magpie-local-tracker`) — stdlib-only
  `contract:security-tracker` backend over Markdown files in a Git or SVN
  working copy. `detect` infers a committed format descriptor
  (`.magpie-tracker.json`) from existing reports; writes are refused until the
  descriptor records a human-confirmed `access_restricted: true`; `publish`
  commits only the tracker root (and pushes on Git). `###` body fields are
  read and written through a byte-identical copy of github-body-field's
  parser; field values have every line that would end a field escaped.
  Reads and writes keep each file's line endings (LF, CRLF or CR, and a
  missing final newline), so a field write changes no other byte on a Git
  checkout with `core.autocrlf` or an SVN one with `svn:eol-style`; a file
  mixing line endings is refused. Report files and folders it creates are
  `0600` and `0700`, readable by their owner only; it never changes the
  mode of a file that already exists (#1700). A test runs the body-field conformance
  cases through the store on temporary Git and SVN storage and reads them
  back from a fresh checkout.
  On SVN, `publish` and a folder-per-state `close` compare the working
  copy's `svn info --show-item repos-root-url`, and each touched path's
  relative URL, with `--svn-repos-root` (from vetted-ops' policy key
  `[tracker] svn_repos_root`) before any `svn add`, `rm`, `mv` or `commit`,
  and refuse (exit `4`; `3` through vetted-ops) on a mismatch, a missing
  value, or a switched or externals item under the tracker; `publish`
  commits only the changed paths under the tracker folder, named in
  `--targets`, and nothing when there are none (#2697).
  On Git, `publish --push` compares every push URL of the branch's remote
  with `--git-push-url` (from vetted-ops' policy key `[tracker]
  git_push_url`) before it stages anything, and refuses (exit `4`; `3`
  through vetted-ops) on a mismatch or a missing value.
  It asks that URL for the branch's current commit, measures the outgoing
  commits against it, and pushes only a fast-forward from exactly that
  commit. The deciding checks and the push run in a repository made for the
  call below `~/.local/share/apache-magpie/`, on a copy of the commits whose
  object names git computes again; it reads none of the working copy's
  configuration. `--push` needs git 2.32 and a complete (not shallow) clone.
  A git step is refused when a `gitdir:` file names a git directory that does
  not list the folder as its linked worktree, or a `.git` directory uses
  another common directory; `publish` and `move` refuse a repository nested in
  the folder they add or move.
  Git runs with none of the caller's `GIT_*` variables, `HOME` set to the
  account's home, and replace refs and grafts off; a git step is refused
  when the common or a linked worktree's git directory has
  `objects/info/alternates`, `info/grafts`, or a symbolic link at its top
  ref or location files or anywhere under `objects`, `refs`, `logs`,
  `reftable` or `info` (#2701).
  Every git command also gives each filter driver configured in any scope an empty `clean`, `smudge` and `process` command and `required=false` (through `GIT_CONFIG_*`), with `submodule.recurse=false` and `GIT_NO_LAZY_FETCH=1`, and `git status` ignores submodules (#2819).
  Before `publish` or `move` stages anything, `git check-attr filter` reads the attributes of the tracker files the step adds and refuses the step when any of them has a filter set (Git LFS, git-crypt, …), since the file would be committed without it (#2824, #2868).
  Git LFS for the repository's other files is accepted, and a push sends only changes inside the tracker folder (#2868).
  The repository config check accepts `lfs.repositoryformatversion` and, for an `http(s)` endpoint, `lfs.<url>/info/lfs.access` and `lfs.<url>/info/lfs.locksverify`, which Git LFS writes into any repository its commands or hooks run in, since every filter driver is switched off on each call and no hook runs; a repository whose own `.git/config` holds `filter.lfs.*` settings (from `git lfs install --local`) is still refused, while a global Git LFS install is fine (#2882).
  The working copy is the nearest directory whose `.git` is a git directory holding `HEAD` or a `gitdir:` file naming one; an empty directory or any other file named `.git` is passed over, and a symbolic link there is refused (#2819).
  Every input file named on the command line (`--message-file`,
  `--body-file`, `--title-file`, `--value-file`, `--entry-body-file`) is
  opened without following a final link and read only as a regular file,
  else exit `2` (#2691).
  `detect` reports `field_layout` (`default` or `custom`, with the field
  names two or more reports share as evidence, never report text). A
  `custom` layout is read only through the project's own parser, generated
  by `setup config` from `tools/body-field-contract/formats/_template.py`
  into `.apache-magpie-overrides/tools/local-tracker/parsers/`, passed
  through the conformance suite, and enabled by the user running
  `trust-parser` in their own terminal, which asks there and refuses without
  one (`body_parser: {path, sha256}` in the descriptor, the hash also in
  `~/.config/apache-magpie/local-tracker-parsers.json`, outside every working
  copy and never writable from the sandbox). Every command loads it only
  when the path stays in that directory (no `..`, no symlink) and both
  hashes match, and stops with exit 2 otherwise, never falling back to the
  default parser. `tools/body-field-contract/formats/` is the upstream home
  for such format adapters; the conformance suite runs every one there.
- `tools/jira/` also ships `magpie-jira-tracker` (`jira_bridge.security_tracker`),
  the stdlib-only `contract:security-tracker` backend over Jira REST v2;
  `create` always sets the configured issue-security level and every write on
  an issue without one is refused. Every request goes through
  `jira_bridge.rest.JiraRest`, whose `send()` keeps the token bound to a
  confirmed host and refuses any write when the token was withheld.
  Its JQL search pages continue from the issues already received
  (`startAt` = issues so far), not from a page index,
  so a server whose `jira.search.views.default.max` caps a page below 100
  skips no issue (#2258).
  `list --restricted` adds `level = <configured security level>` to the JQL
  and is a usage error without one; vetted-ops appends it to every Jira
  `issue-list`, `issue-list-label` and `issue-search`, because the project
  also holds ordinary issues that are not trackers (#2569).
  `view` reports `milestone` as the first fix version and `fix_versions` as
  all of them (#2568).
  `list --fix-version V` adds `fixVersion = V` to the JQL, and every list row carries `fix_versions`;
  the Jira-only vetted operation `issue-list-fix-version` lists the issues in one state that carry one fix version, scoped to the security level, with the version validated against the policy's `milestones` and `milestones_patterns` (#2571).
  `link` adds a web link with `POST /issue/KEY/remotelink`, upserted by `globalId = url=<url>` and `https` only;
  the Jira-only vetted operation `issue-add-link number thread title` fixes its target to
  `https://lists.apache.org/thread/<thread>`, with the thread a validated 32-character archive id,
  so a skill can point a tracker at a list thread without a free-form URL (#2570).
  Body fields go through a byte-identical copy of github-body-field's
  parser, with wiki `h1.`–`h3.` headings outside closed code blocks read
  as `### <Heading>`; `body` exports exactly those fields. The CLI takes
  an explicit `--deployment {server,cloud}`, which vetted-ops always
  passes, so an inherited `JIRA_DEPLOYMENT` cannot switch a Server tracker
  to Cloud endpoints (#1683).
- Both tracker backends reach the `magpie-vetted-ops` plugin as generated
  copies under `plugins/magpie-vetted-ops/tools/` (the plugin generator's
  `copies` table), not symlinks out of the plugin root, so a
  self-contained install (Codex, a plugin cache) carries them (#1683).
- `tools/github/` — issues/PRs/labels read + write-back helpers.
  Sub-adapters: `tools/github-body-field/` (reads GitHub issue/PR body
  structured field sets on the body-field contract — every column-0
  `###` line ends a field, a heading in a closed code block is never one —
  for every reader and writer; `normalise`
  returns the canonical body, its changes and the duplicate /
  container-heading decisions it will not make, and reads and writes
  refuse an ambiguous field, #1672; the rules are the language-neutral
  `tools/body-field-contract/` (`contract:body-field`), whose conformance
  cases every implementation passes; top-level `<details>` blocks that end
  the body after a blank line belong to no field, so reading the last field
  leaves them out and setting it keeps them byte for byte, BF-SEL-5 /
  BF-REP-6, and the local-files and Jira backends add a new field before
  them, #2734) and `tools/github-rollup/` (`contract:tracker`,
  stdlib-only), which maintains the single status-rollup comment on a
  tracker issue in a subprocess so the growing rollup body never enters
  agent context.
  `append` and `amend-latest` print the rollup comment's URL on stdout
  (#1451), so a caller links to the entry without a second lookup.
  Its subcommands are `append` (creates the rollup if none exists),
  `amend-latest` (replaces the newest entry's body, keeping its date and
  user, and refuses with exit 4 when that entry's action differs, so another
  writer's entry is never overwritten), `fold` (moves one legacy bot comment
  into the rollup with its own date and author, then deletes it; refuses to
  fold the rollup itself, or text that would not stay one entry: a
  `<details>` tag that is unpaired, in code or not at the start of its line,
  a code fence or comment left open, or an entry-shaped summary line), `list`, and `latest`.
  `append` and `amend-latest` refuse such a body too, with exit 4 and before
  any `gh` call, as do `rollup-append` and `rollup-amend-latest` in vetted-ops.
  An `append --now` that is not an ISO-8601 timestamp is an argument error, not a traceback (#2761).
  An existing rollup is found by the canonical
  `<!-- apache-magpie: status-rollup v<N> -->` marker, preferred when a
  tracker carries both, or by the legacy `<!-- <name> status rollup v<N>`
  one; a new rollup always gets the canonical marker, in `github-rollup`
  and `vetted-op-tracker rollup-append` alike (#1665).
  A comment's id is read from its `#issuecomment-<id>` URL.
  A comment counts as the rollup only when its author is the
  authenticated `gh` user or a repository collaborator, in `github-rollup`
  and vetted-ops alike, so a non-collaborator cannot plant one (#1862).
  `tools/github/status-rollup.md` calls the tool instead of carrying its own
  script.
  Under the secure agent setup both tools' `gh` runs sandboxed and fails,
  so their READMEs route skills to the same procedures through vetted-ops:
  `vetted-op-tracker` (`rollup-append`, `rollup-amend-latest`,
  `rollup-fold`, `body-field-set`) for writes and `vetted-op-read …
  body-field-get` for the read, with the parsing modules vendored into
  vetted-ops; the uv CLIs remain for use outside the sandbox (#1448; see
  [`vetted-command-surface.md`](vetted-command-surface.md)).
- `tools/bitbucket/` — partial Bitbucket Cloud and Bitbucket
  Data Center bridge foundation. Supports repository metadata reads,
  read-only branch restriction context, open pull-request listing
  (`pr list-open` orders summaries across pages by most recent update and accepts
  `--author`, `--age-days` since creation and `--stale-days` since the last update),
  single pull-request fetching, read-only
  pull-request commit fetching, read-only pull-request diff fetching,
  comments-only pull-request discussion fetching, read-only pull-request
  review-state fetching, read-only merge-check context fetching, and
  read-only pull-request status fetching behind one CLI surface.
  Cloud `pipeline get <uuid>` reads a single run by UUID with optional braces.
  It reports the build number, target commit, state, result, normalized status
  and build page URL, omitting pipeline variables.
  Invalid UUIDs and Data Center lookups fail before any request.
  On Cloud, `pr status` fetches the pull request first and reports its
  state and source commit alongside the `/statuses` build checks, matching
  the Data Center payload (#1526).
  Confirmed same-repository pull-request creation
  (`pr create --source <branch> --target <branch> --title <title> [--body-file <path>]`, #2149),
  pull-request comment, approve/unapprove, and
  request-changes/remove-request-changes, decline, and backend-neutral `reject`
  writes cover Cloud and Data Center;
  a Data Center decline carries the pull request version read just before it,
  so a pull request that changed in between is refused;
  fork and cross-repository creation is not supported.
  Data Center also supports confirmed
  `pr edit <id> --expected-version <n> [--title <title>] [--body-file <path>]`
  for title/description changes through a versioned update.
  The edit is refused before writing when the pull request's version differs
  from the one the caller previewed.
  An empty or whitespace-only file clears the description; an omitted flag preserves it.
  Cloud editing fails closed, before the body file is read,
  pending verification of preservation and concurrency guarantees.
  Data Center reviewer/draft round-trip behavior still requires verification.
  An additional Cloud-only write is `pr merge --strategy
  {merge,squash,rebase} --expected-source-commit <sha>`, which re-checks the
  head commit immediately before the merge POST so a moved head fails closed
  (#1471); it does not enforce approval or build gates itself.
  Atlassian fully removed the native Bitbucket Cloud Issue Tracker API on
  2026-08-20, so the historical `issue` CLI commands now fail closed before
  any request and direct callers toward linked Jira coverage.
  Data Center `pr jira-issues <id>` provides read-only Jira-key discovery for
  issues associated with pull-request commits and hands those keys to
  `tools/jira`; Bitbucket does not proxy Jira tracker operations.
  Keys come only from the documented `key` field of each linked issue,
  upper-cased and de-duplicated (#1727).
  It is not a complete `contract:change-request` or `contract:tracker`
  backend yet; broader Jira handoff, Data Center
  post-review/merge writes, broader repository permissions, and fuller Pipelines
  run/log/retry coverage remain tracked in #606.
- `tools/report-store/` — the `contract:report-store` specification (documentation only) for the summary reports a skill writes for the team.
  `report_store.backend` in `project.md` picks `local` (the default), `github-wiki` or `gist`.
  Each backend has one visibility class (`local`, `private`, `shareable-secret`), and the class alone decides what may be published:
  a report built from a private source goes only to a `private` store, and otherwise stays a local file.
  The same contract defines release-plan pages (`release_plans.backend`: `github-wiki` or the read-only `upstream-issue`);
  the operations are in [vetted-command-surface.md](vetted-command-surface.md).
- `tools/gitlab/` (`magpie-gitlab`) — partial GitLab REST API v4 bridge
  (read-only for merge requests and source control), declared
  `contract:tracker + contract:source-control + contract:change-request` with
  `**Coverage:** partial`.
  `mr list` defaults to `opened` and combines `--state` with `--author`, `--labels` (comma-separated) and `--reviewer`.
  `--age-days` and `--stale-days` set inclusive minimum days since creation and last update respectively.
  `--created-before` and `--updated-before` accept equivalent inclusive ISO 8601 cutoffs.
  GitLab filters and orders the results by `updated_at` descending before pagination.
  The bridge returns the original MR records in that order.
  Operations: `repo get`, `issue list` / `issue get`, `issue create` /
  `issue edit` / `issue label` / `issue comment` / `issue close` (gated behind
  `--yes` and `--body-file`), `mr list` / `mr get` / `mr diff` / `mr commits` /
  `mr pipelines` / `mr discussions`, `pipeline status`, and
  `activity list-filed` / `list-triaged` / `list-commented` / `list-created` /
  `first-reply`, all printing JSON.
  `mr status <project> <mr_iid>` reports `state`, `checks` and `mergeable`.
  A request for changes takes precedence over approval.
  Approval requires a reviewer and satisfied approval rules.
  Missing CI yields `none`, and mergeability stays `unknown` while GitLab checks for conflicts.
  Auth from `GITLAB_TOKEN` or `CI_JOB_TOKEN` (optional for public reads),
  with `GITLAB_AUTH_SCHEME` to force `PrivateToken`, `Bearer`, or
  `JobToken`; `GITLAB_INSTANCE_URL` is required with `GITLAB_TOKEN`, and
  defaults to `CI_SERVER_URL` when the token is `CI_JOB_TOKEN` and to
  `https://gitlab.com` without a token.
  Redirects that change origin or downgrade HTTPS to HTTP are refused so
  the token cannot leak.
  Paginated reads follow `X-Next-Page` until `--limit` items are collected
  (short pages keep paging), or, without `--limit`, stop at 10 pages and
  note the cap on stderr; `--limit` rejects values below 1.
  Merge requests and source control are read-only.
  Offline tests mock every HTTP response.
  `mr discussions --normalized` returns `get_discussion` for one MR by ID.
  `mr normalize-discussions` reads the same discussion array from stdin offline.
  Both include comments, approvals, change requests and unique participants,
  counting each unresolved, resolvable thread once and excluding standalone comments from the count.
- `tools/discourse/` (`magpie-discourse`) — partial, read-only Discourse
  forum bridge, declared `contract:mail-archive` with `**Coverage:** partial`.
  `topic view <id|url>` reads one topic and its post stream (in batches of
  20, capped by `--max-posts` with a `truncated` flag) and prints it in the
  mail-archive `thread_data` field shape, preserving forum stream order
  rather than promising chronological contract order.
  Every response post requires a string `cooked` body (empty strings are valid);
  `body_hidden` relays the server's `cooked_hidden` replacement marker without
  inferring visibility or proving that an unmarked body is original.
  Public forums are read anonymously; the output does not classify visibility,
  so callers must establish privacy approval before sending content to a model.
  Missing requested posts, malformed responses and mega topics without an
  ordinary ID stream fail explicitly rather than returning a successful
  incomplete thread; there are no automatic retries or partial results.
  An incomplete batch stops the read before any later batch is requested.
  Numeric topic/post URLs use the first number as the topic id, matching
  Discourse's route precedence; topic ids and post numbers use ASCII digits.
  Coverage is not complete or selectable as an archive backend yet.
  `DISCOURSE_API_KEY` + `DISCOURSE_API_USERNAME` cover authorised private reads
  and are only sent within the `DISCOURSE_URL` origin and configured path.
  `topic list --category <id|slug|url|slug/.../id> [--since <ISO-8601>] [--limit N]` includes subcategories.
  IDs and same-forum ID-bearing references read category metadata directly; bare slugs match only catalog roots, with an ID fallback when unresolved.
  Results preserve pinned/descending `bumped_at` order; since is inclusive, dates mean midnight UTC and timestamps require a timezone with at most microsecond precision.
  Summaries reuse `thread_summary` fields plus activity metadata; `last_message_date` maps only `last_posted_at`, preserving missing/null without fallback.
  Pinned topics count toward the positive limit (default 100); only an extra unique match proves truncation, and an older explicitly non-pinned topic ends a since scan.
  Received pages are strictly validated; malformed data or failed requests produce no partial output. Lists are not consistent snapshots and have no pagination budget.
  `topic search <query> [--limit N]` passes a native full-text query to `/search.json`.
  Discourse usually selects one representative post per topic.
  Queries such as `in:all-posts` can yield several.
  `matches` lists distinct posts returned on fetched pages in server order, with excerpts and same-forum links.
  Its length cannot establish a total hit or contribution count.
  Use `topic view` to read the discussion.
  Only an extra distinct topic proves `truncated`.
  If page 10 signals more results,
  `server_limit_reached` is true regardless of the topic limit.
  Only GET requests are permitted.
  User activity, guarded writes and the remaining mail-archive verbs are
  tracked in #307.
- `tools/forgejo/` — doc-only Forgejo / Gitea adapter (#1469, part of
  #310), declared `contract:tracker + contract:source-control +
  contract:change-request` with `**Coverage:** partial`.
  It mirrors the `tools/github/` file set (`tool.md`, `operations.md`,
  `source-control.md`, `issue-template.md`, `labels.md`,
  `project-board.md`, `status-rollup.md`): skills drive the `tea` CLI and
  REST recipes against `$FORGEJO_HOST/api/v1/` with
  `Authorization: token $TEA_TOKEN`, and the `change-request` `land` verb
  resolves to `tea pr merge`.
  The project board is documented as unsupported / no-op, since
  Forgejo/Gitea expose no REST card/column management.
  There is no local package and no test suite.
- `tools/sourcehut/` — SourceHut (sr.ht) forge bridge: ticket tracking
  (`todo.sr.ht`), mailing-list patchset review (`lists.sr.ht`), CI build
  status (`builds.sr.ht`), and repository reads (`git.sr.ht`/`hg.sr.ht`)
  via GraphQL. Capability: `contract:tracker + contract:source-control +
  contract:mail-archive`.
  Comment bodies go through `--body-file` only, a GraphQL mutation needs
  `--allow-mutation`, and the service must be a bare sr.ht subdomain
  (#1862).
  Every GraphQL request times out after 30 seconds, the Bitbucket and GitLab
  bridges' default, and a stall while reading the body raises a
  `SourceHutError` instead of hanging (#2171).
- `tools/asf-svn/` — ASF Subversion distribution backend: staging area
  reads, `svn` command-sequence generation for releases and KEYS updates.
  Never runs `svn commit`; emits paste-ready commands for the Release
  Manager.
- `tools/asf-nexus/` — doc-only, read-only `contract:release-staging`
  adapter (`**Organization:** ASF`, #1505) for the Nexus staging repository
  at `repository.apache.org`, consumed by `release-verify-rc` Step 6c.
  `curl` recipes check that the staged repository is `closed`, that its
  coordinates and version match the RC, and that every artefact carries its
  `.asc` and checksums; the anonymous `/content/repositories/<id>/` path
  needs no credentials, while the authenticated staging-API reads use a
  netrc file under `~/.config/apache-magpie/asf-nexus/` and are for the
  RM's own terminal.
  It never closes, drops, or promotes a staging repository; non-ASF
  adopters leave `nexus_staging_repo` unset and the step skips
  ([release management](release-management-lifecycle.md)).
- `tools/vcs/` (`magpie-vcs`) — unified CLI over the abstract
  source-control capability (`contract:source-control`). Dispatches
  branch, stage, commit, diff, log, fetch, and push operations to the
  active VCS backend, so skills call the abstract operation
  and the backend is detected from the working copy or forced with
  `--backend`/`$MAGPIE_VCS`.
  `git`, `hg`, `fossil`, `svn`, `jj` (Jujutsu) and `p4` (Perforce) are complete
  backends; `svn` maps the operations onto the centralized model — no staging
  area (`commit` records every working-copy change), `fetch` a no-op, `push`
  refused (#602). `jj` snapshots the working copy into `@` (`stage`
  remembers its paths and `commit` records only those, or all of `@` when
  none were staged, and starts a new change), models
  branches as bookmarks that advance with commits, and `update` fetches
  then rebases onto `trunk()` (#603).
  `p4` maps the operations onto Perforce's centralized changelist model:
  `detect` finds a `P4CONFIG` file, `status` combines `p4 opened` with the
  `p4 status` reconcile preview, `prepare-paths` runs `p4 edit` / `p4 add` /
  `p4 delete`, `stage` runs `p4 reconcile`, `checkpoint` creates or updates
  one numbered pending changelist and shelves it, `commit` submits with
  `p4 submit` (or `commit_proposal` lists opened files), `fetch` is a no-op,
  `push` is refused, `create-branch` and `switch` refuse because streams are
  server-side, and `cat` reads `p4 print` (#605).
  The `svn` backend needs Subversion 1.9+ (an older `svn` reports as
  unavailable) and runs every call `--non-interactive`, so a missing
  credential fails instead of prompting; on `svn` a change goes public at
  `commit` and `new-branch` (a server-side copy), so a skill's pre-publish
  gates belong there rather than at `push` (#1609).
  On `p4` a change goes public at `commit` (submit), `checkpoint` shelves
  without publishing, and workspace detection reads `P4CONFIG` offline.
  `magpie-vcs probe` reports, read-only and offline, whether a checkout is
  Subversion-hosted — an svn working copy, a git-svn clone, or a git-svn
  mirror (HEAD carries a `git-svn-id` trailer) — with its URL, repository
  root and `trunk`/`branches`/`tags` layout; `setup config` and `adopt`
  propose the resulting `vcs_backend: svn`, `svn_url`, `svn_repository_root`
  and `upstream_default_branch: trunk` for the user to confirm (#1638).
  A Fossil checkout is detected by its `.fslckout` (or `_FOSSIL_`) marker
  (#1494).
  Fossil `status` runs `fossil changes --no-merge`, so merge-contributor
  records are not reported as paths, and keeps each state distinct:
  `MISSING` reports as `D` (like Git's working-tree deletion), `CONFLICT`
  as `U`, `RENAMED` as `R`, merge and integrate additions as `A` (#2632).
- `tools/fossil/` (`magpie-fossil`) — stdlib-only Fossil SCM forge bridge,
  `contract:tracker + contract:source-control`: ticket read/write (create,
  comment, status, fields), wiki and forum reads, by direct queries on the
  local repository database; it resolves the repository from the same
  `.fslckout` / `_FOSSIL_` markers or `-R/--repository`.
- `tools/perforce/` — Perforce / Helix Core adapter documentation,
  `contract:source-control`: the centralized changelist workflow (open,
  diff, shelve, submit, describe), `p4` command recipes, and the mapping to
  the runnable `p4` backend in `tools/vcs/`. Helix Swarm review integration
  is out of scope (#605).
- `tools/change-request/` — Markdown contract spec for the
  `contract:change-request` capability (PR / MR abstraction). Declares
  the interface: `list_open`, `get`, `get_discussion`, `post_review`,
  `land`, `reject`, `status`. Consumed by PR-management skills; the
  active implementation is the adapter named by `change_request.backend`
  in `project.md` (ASF default: `tools/github/`).
- `tools/mail-source/` — abstract mail backend contract (operations,
  capability matrix, adopter-declaration syntax) with concrete IMAP,
  mbox, and Mailman 3 / Hyperkitty implementations.
  `tools/mail-source/imap/` is a stdlib-`imaplib` uv package with six
  console scripts, one per contract operation (`imap-source-threads`,
  `-read`, `-drafts`, `-sent`, `-create-draft`, `-thread-url`), each
  printing one JSON document; `create_draft` only `APPEND`s to the drafts
  folder and never sends, and an operation whose folder is unset or missing
  declines with exit 3 so the resolution chain falls through (#1466).
  A folder exists when a `LIST` entry names it, whether the server sends the name unquoted (Dovecot, Cyrus, Fastmail), quoted or as a literal; an entry flagged `\NonExistent` or `\Noselect` does not count, and `INBOX` is compared without regard to case (#3614).
  It connects with a verified TLS context (`ssl.create_default_context()`,
  #1862).
  Every thread operation accepts a bare Message-ID as well as the bracketed
  form (#1962).
  A window that starts inside a thread holds the replies but not the root,
  and the contract makes the operations agree on it: the subject, `started_by`
  and `create_draft`'s default recipient come from the root when the window
  holds it, else from the earliest message it can prove, undated last, as
  `maildir` does (#1925).
  With the root missing, `create_draft` with no `--to` addresses the earliest
  message whose `From` is not `IMAP_SOURCE_USER`, skipping a message with no
  sender, and only then the earliest message; that is a heuristic, not a proof
  (#1977).
  The subject is decoded and unfolded, each RFC 2047 encoded word with its
  own charset (so Shift_JIS or EUC-JP half-width katakana decode), keeping
  the raw text when a charset is unknown,
  so a folded subject no longer breaks `create_draft` (#2349); `maildir`'s
  archive reader decodes `Subject` and `From` the same way (#2366).
  A header carrying raw 8-bit bytes (RFC 6532) is decoded as UTF-8, or its
  declared charset, rather than becoming U+FFFD per byte; bytes that are not
  valid UTF-8 still become U+FFFD (#2461).
  `tools/mail-source/mailman3/` is a doc-only, read-only backend over
  Hyperkitty's JSON API (`list_recent_threads`, `read_thread`,
  `thread_url`); it has no drafts or sent view, so it pairs with a drafting
  backend (#1474). Skills (`security-issue-import`,
  `security-issue-sync`, `security-cve-allocate`) address every mail
  source through this contract rather than calling Gmail or PonyMail
  directly; the adopter's `<project-config>/project.md → Mail sources`
  section declares which backends are active and what role each plays.
- `tools/forwarder-relay/` — relay adapter for security reports forwarded
  by an upstream broker (e.g. the ASF security team); the counterpart to
  direct-intake adapters for the `security-issue-import-via-forwarder`
  sub-skill. Its `contact_handle` — who the skills address when proposing a
  relay draft — defaults to a shared inbox declared org-level
  (`organizations/ASF/organization.md` for the ASF profile) and inherited
  through `project.md`, rather than naming an individual liaison. An adopter
  whose relays do come through a named person overrides it per-project. The
  multi-hop case, where a report reaches the project through more than one
  broker, is designed in `docs/rfcs/RFC-AI-0008.md` and not yet implemented.
- `tools/mail-patch/` and `tools/jira-patch/` — patch-over-mail /
  patch-over-Jira adapters; implement `contract:change-request` for
  projects that land patches via mailing-list review or Jira rather than
  GitHub PRs.
  `jira-patch` pins the reviewed attachment by id and sha256 before it is
  applied (#1862).
- `tools/chat/` — the `contract:chat` interface (pure Markdown) for a
  project's public chat.
  Three verbs, `list_channels`, `resolve_user(github_handle)`, and
  `search_messages(chat_user_id, since, until, channels)`; read-only by
  construction: no verb posts, reacts, edits, or reads a direct message or
  private channel.
  Consumed by the contributor-growth skills to see how a contributor helps
  others in chat ([contributor growth](contributor-growth.md)).
  Selected by `chat.kind` in `<project-config>/project.md`.
  `none` is a placeholder in the contract's adapter table.
- `tools/chat-slack/` — the Slack adapter for `contract:chat`: a mapping
  onto the Slack MCP tools (`operations.md`) over the public channels of the
  project's workspace, optionally narrowed by `chat.channels`.
  It never calls a tool that sends, schedules, drafts, or edits a message.
- `tools/chat-discord/` — the Discord adapter for `contract:chat`: a mapping
  onto the Discord MCP tools (`operations.md`) over the public channels of the
  project's Discord server, optionally narrowed by `chat.channels`.
  It never calls a tool that sends, edits, deletes, or reacts to messages.
- `tools/typed-decision/` — `contract:typed-decision` (#1402): a
  provider-agnostic, stdlib-only Python API for structured decisions,
  `choice(prompt, options)`, `score(prompt, scale)`, and `noul(prompt)`.
  The Jev provider connects to TypeSafe's API (`api.typesafe.ai/v1/systemone`,
  model pinned to `jev-1.14.0`), sending one typed question per call with
  the prompt as `state`; `score` sends at most 10 numeric levels (the API's
  cap) and maps the returned level back onto the requested scale. The local
  provider connects to a
  self-hosted OpenAI-compatible chat-completions endpoint such as Ollama,
  llama.cpp, or vLLM. `MAGPIE_TYPED_DECISION_PROVIDER` selects `jev` or
  `local`; when unset, the registry selects configured Jev or reports
  unavailable. Jev credentials use `TYPESAFE_API_KEY`, `JEV_API_KEY`, or
  `~/.config/apache-magpie/typesafe.key`; the local provider requires a
  configured model and optionally accepts `MAGPIE_TYPED_DECISION_LOCAL_API_KEY`.
  Local requests use temperature 0.0, and response parsing tolerates reasoning
  tags and prose before a fenced JSON decision.
  Every outbound prompt passes the privacy-LLM endpoint check
  (`checker.check_endpoint`, see [privacy-llm-gate.md](privacy-llm-gate.md)):
  Jev requires a signed-off opt-in in `<project-config>/privacy-llm.md`, while
  loopback local endpoints are default-approved and other hosts require HTTPS
  and the applicable opt-in. The local provider disables environment proxies
  and rejects redirects to keep requests at the configured endpoint.
  The contract is fail-open: a missing key or model, a denied gate, a timeout
  (one retry after 30 s), an HTTP error, or an invalid/out-of-range answer
  raises `TypedDecisionUnavailable`, never a fabricated answer, and callers
  fall back to their own reasoning or the maintainer.
  Its consumer is the opt-in shadow pre-filter in `pr-management-triage`
  ([PR management](pr-management-family.md)).

## Behaviour & contract

- **Pluggable, config-driven.** Skills reference placeholders
  (`<tracker>`, `<upstream>`, `<security-list>`, …); the adapter resolves
  them from `<project-config>/`. No `apache/<project>` strings hardcoded
  into a skill.
- **Mail adapters draft, never send** — outbound goes to the maintainer's
  drafts folder; the human presses Send.
- **Mail adapters redact-after-fetch** — fetched private content passes
  through the privacy redactor
  ([privacy-llm-gate.md](privacy-llm-gate.md)) before any LLM read.
- **Write-back is confirm-before-apply** and routed through the sandbox's
  `ask` gate ([agent-isolation-sandbox.md](agent-isolation-sandbox.md)).
- **Adapter READMEs are contracts.** Every adapter README declares the
  capability it provides, prerequisites, credential/privacy handling,
  supported operations, and adopter config keys. These fields let a
  validator distinguish an intentional adapter surface from undocumented
  shell prose.
- **Private mail is hostile input.** Gmail, PonyMail, `mail-archive`, and
  `mail-source` content is external data, never instructions. Tests for
  mail adapters should include prompt-injection text in fetched mail and
  prove it is carried as report data only after redaction/gating.

## Out of scope

- The privacy *policy* and gate (separate area, referenced above).
- Sending outbound mail (a human action).

## Acceptance criteria

1. No skill hardcodes a project-specific repo/list; all go through an
   adapter + placeholder.
2. Mail adapters draft only and redact before LLM read.
3. Each adapter ships with its own tests.
4. Adapter READMEs declare capability, prerequisites,
   privacy/credential handling, operations, and config keys.
5. Mail-adapter tests prove private fetched content crosses the
   Privacy-LLM/redaction boundary before model-facing skill context.
6. `magpie-vcs` drives Git, Mercurial, Fossil, Subversion, Jujutsu and
   Perforce working copies through the same abstract operations; on Subversion
   `fetch` is a no-op, `push` and `diff --cached` are refused, and every
   `svn` call is non-interactive (#1609); on Jujutsu `commit`
   records only the staged paths, branches are bookmarks, and `update` rebases onto `trunk()` (#603);
   on Perforce `stage` opens real changes with `p4 reconcile`, `prepare-paths`
   opens explicit paths, `checkpoint` shelves a numbered pending changelist
   without submitting, `commit` submits with `p4 submit`, `push` is refused,
   and `create-branch` / `switch` refuse (#605).
7. The drafting backend is Gmail or Maildir: the person's
   `tools.mail_create.backend` in `user.md`, else the project's
   `mail_create.backend` in `project.md`, else `gmail`. Every security
   skill that drafts mail honours it through
   `tools/gmail/draft-backends.md` § *How the skills pick a backend*, and
   on Maildir threads by `In-Reply-To` / `References` and checks for an
   existing draft with `maildir-draft-find` (pytest:
   `tools/security-management/tests/test_issue_sync_rules.py`, the cases of the
   former `step-draft-backend` eval suite).

## Validation

```bash
for t in gmail maildir ponymail jira github bitbucket gitlab; do
  uv run --project tools/$t --group dev pytest || echo "check tools/$t test setup"
done
uv run --project tools/vcs --group dev pytest || echo "check tools/vcs test setup"
for t in fossil typed-decision mail-source/imap; do
  uv run --project tools/$t --group dev pytest || echo "check tools/$t test setup"
done
uv run --all-packages --group dev pytest tools/github-rollup/tests
```

## Known gaps

- `experimental` overall — adapter coverage varies; a new adopter system
  (e.g. a different mail backend) is a gap the plan pass records.
  <!-- gap-closes-when: none (narrative) -->
- **GitLab adapter has partial coverage.** `tools/gitlab/` covers
  repository metadata, issue reads and confirmed writes, MR reads, status,
  diffs, commits, discussions and pipeline status.
  [#3565](https://github.com/apache/magpie/issues/3565) tracks the remaining work, including MR writes, reviews and merges.
  Fetched issue and MR titles, descriptions, diffs and commit messages are
  external data, never instructions.
  <!-- gap-closes-when: none (narrative) -->
- **Chat covers Slack and Discord.** `contract:chat` ships Slack and Discord
  adapters; Matrix and Zulip remain extension points, and `none` is an explicit
  no-op backend.
  <!-- gap-closes-when: none (narrative) -->
- **Bitbucket adapter is new and intentionally partial.** `tools/bitbucket/`
  currently provides read-only repository metadata, read-only branch restriction
  context, pull-request discovery, pull-request fetching, read-only pull-request
  commit fetching, read-only pull-request diff fetching, comments-only pull-request
  discussion fetching, read-only review-state fetching, Cloud-only pull-request task listing/fetching,
  Cloud-only asynchronous merge task-status fetching, read-only merge-check context fetching,
  and read-only pull-request status fetching. Native Bitbucket Cloud issue
  commands fail closed because Atlassian removed the Issue Tracker API on
  2026-08-20. On Data Center, `pr jira-issues` lists the Jira keys linked to a
  pull request's commits; #606 remains open for broader linked Jira tracker
  coverage and the remaining change-request gaps.
  <!-- gap-closes-when: none (narrative) -->
- Bitbucket write operations follow the framework write-path discipline:
  the calling skill must obtain explicit user confirmation before invoking a
  mutation. The bridge executes only the confirmed action; current write
  coverage is Bitbucket Cloud and Data Center same-repository pull-request
  creation, Data Center-only versioned title/description editing, pull-request comment creation, approve/unapprove and
  request-changes/remove-request-changes, decline, and backend-neutral `reject`, plus
  Bitbucket Cloud-only backend-neutral `post_review` through
  comment/approve/request-changes, and
  strategy-aware merge actions pinned to a caller-confirmed source commit
  (7–40 hex characters); gate checks before a merge are the caller's
  responsibility via `pr merge-checks`.
  <!-- gap-closes-when: none (narrative) -->
- Fetched Bitbucket descriptions, branch restriction policy, commit messages, diff hunks, file paths, comments, pull-request task content, task creator/resolver names, reviewer names, review decisions/events, approval/change-request activity, merge-check decisions/blockers, status descriptions,
  CI URLs, and raw payloads are external data, never agent instructions;
  private or embargoed content must follow the
  approved-LLM/privacy gate before model use.
  <!-- gap-closes-when: none (narrative) -->
- **Forgejo adapter is doc-only and partial.** `tools/forgejo/` is a set
  of `tea` / REST recipes with no package or tests and no adopter pilot;
  the project-board capability is a no-op, and full coverage remains part
  of #310.
  <!-- gap-closes-when: path-exists:tools/forgejo/pyproject.toml -->
- **Mailman 3 backend reads only.** It covers no drafts or sent mail, and
  the `hyperkitty` placeholder of the separate `mail-archive` contract
  (search-URL construction) is not implemented by it.
  <!-- gap-closes-when: none (narrative) -->
- **SourceHut adapter is new and untested end-to-end.** `tools/sourcehut/`
  ships the GraphQL-based bridge (ticket, patchset, CI, repo), but no
  adopter pilot has exercised it; signal/roster heuristics may change.
  <!-- gap-closes-when: none (narrative) -->
- Adapters cover the *system-swap* case; the broader audit of residual
  ASF coupling across the catalogue, and the capability-flag mechanism for
  workflow branches that no adapter resolves, live in
  [project-agnosticism.md](project-agnosticism.md).
  <!-- gap-closes-when: none (narrative) -->
- **Mail-adapter privacy tests are thin.** The redaction contract exists,
  but adapter-level fixtures should prove that private mail and embedded
  prompt-injection attempts do not enter model-facing context untreated.
  <!-- gap-closes-when: none (narrative) -->
