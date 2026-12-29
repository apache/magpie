<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Local file tracker](#local-file-tracker)
  - [Prerequisites](#prerequisites)
  - [Invocation](#invocation)
  - [The descriptor](#the-descriptor)
  - [Custom field layouts](#custom-field-layouts)
  - [Default format](#default-format)
  - [Confidentiality](#confidentiality)
  - [Line endings and keywords](#line-endings-and-keywords)
  - [Publishing](#publishing)
  - [Testing](#testing)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Local file tracker

**Capability:** contract:security-tracker + contract:body-field

**Kind:** implementation

**Vendor:** agnostic

A security tracker kept as Markdown files in a folder of a private Git or SVN working copy.
It implements the [security-tracker contract](https://github.com/apache/magpie/blob/main/tools/security-tracker/contract.md),
so the `security-*` skills run against it unchanged when a project sets `tracker.platform: local-files`.

It is for teams that already keep their reports as files — often in a private SVN area or a private repository —
and for teams that want the tracker to be nothing more than text they can read, grep, diff and review.
When reports already exist, the tool learns their layout and writes new reports the same way;
when there are none, it uses the default format below.

## Prerequisites

- **Runtime:** Python 3.14+ run via `uv` (stdlib only; `###` body fields are read and written through a byte-identical copy of [`github-body-field`](https://github.com/apache/magpie/blob/main/tools/github-body-field/README.md)'s parser, `body_field_format.py`, kept exact by a test).
- **CLIs:** `uv`; `git` or `svn` for `pending` / `publish` and for history-preserving moves; `gh` is used by `doctor` only, to read a GitHub remote's visibility.
- **Credentials / auth:** None of its own. `publish --push` uses whatever credentials the working copy already pushes with.
- **Network:** Offline for every tracker operation. `publish --push` reaches the configured push URL, and `doctor` may call the GitHub API through `gh`.

## Invocation

```bash
uv run --project <framework>/tools/local-tracker magpie-local-tracker --root <tracker-root> <operation> [args]
```

`--root` is the tracker folder, resolved from `tracker.local.root` in `<project-config>/project.md`
(or the `MAGPIE_LOCAL_TRACKER_ROOT` environment variable).
Every operation of the contract is a subcommand with the arguments, JSON output and exit codes the contract defines:
`view`, `list`, `labels`, `field-get`, `create`, `edit`, `field-set`, `comment`, `close`, `reopen`,
`rollup-append`, `rollup-amend-latest`, `attach`, `body`, `pending`, `publish`, `doctor`.

Two subcommands are this backend's own, used by `/magpie-setup config`:

| Subcommand | What it does |
|---|---|
| `detect [--write] [--force]` | Reads the existing reports, prints the inferred format with the evidence behind every decision, and with `--write` saves it as the descriptor. |
| `init [--force]` | Saves the default descriptor in an empty tracker folder. |
| `trust-parser <path> --sha256 <hash>` | Records a reviewed [custom body parser](#custom-field-layouts); asks the user on the terminal, so the user runs it, never an agent. |

Both take `--prefix` (ID prefix for new reports), `--url-template` (a browse URL with `{path}`),
and `--access-restricted` with an optional `--access-note` — see [Confidentiality](#confidentiality).

## The descriptor

The format lives in `<root>/.magpie-tracker.json`, committed with the reports so everyone on the team writes the same shape.
It records:

| Field | Meaning |
|---|---|
| `layout` | `folder-per-issue` (`<root>/<ID>/<issue_file>`) or `file-per-issue` (`<root>/<ID>.md`). |
| `issue_file` | The report file inside a folder; `{id}` stands for the folder name. |
| `metadata` | `front-matter` (a `---` block) or `bold-fields` (`**Key:** value` lines). |
| `keys` | Contract role → the key the team uses: `title`, `state`, `labels`, `assignees`, `milestone`, `author`, `created`, `updated`. An empty key means the role is not stored. |
| `title_source` | `key`, or `h1` when the title is the report's first `# ` heading. |
| `id` | `prefix`, zero-pad `width`, and `slug` when names carry a title slug (`2024-007-xss-in-login`). |
| `state` | `mode: field` (a metadata value) or `mode: directory` (a sub-folder per state, such as `open/` and `closed/`), and the values or folder names that count as open and closed. |
| `field_heading_level` | The heading level of body fields (`###` by default). At `###` the [body-field contract](https://github.com/apache/magpie/blob/main/tools/body-field-contract/contract.md) applies: every column-0 `###` line ends a field, code block or not, a heading inside a closed code block is never a field, a duplicate or disputed field is refused (exit `4`), and a field value has every line that would end a field escaped with a leading `\`; a whole report (`create`, `edit`) has every `###` line inside a closed block escaped and a fence it leaves open closed in its own field. Another level keeps the heading-level section split. |
| `field_layout` | `default` (`###` field sections, or the `field_heading_level` split), or `custom`: the reports keep their fields another way and are read only through `body_parser`. |
| `body_parser` | `{path, sha256}` of the project's own parser for a `custom` layout, written by `trust-parser`; see [Custom field layouts](#custom-field-layouts). |
| `comments_mode`, `rollup_mode` | `file` (beside the report) or `section` (a `## ` heading at the end of the report). |
| `url_template` | Optional private browse URL, for example a ViewVC or gitweb address. Without it, the `url` field is the path relative to the working copy. |
| `access_restricted` | The human-confirmed access check that unlocks writes. |

Detection decides each field from what is present: state folders, file or folder names that look like IDs,
the majority metadata style and key names (`Status` or `state`, `Tags` or `labels`, …),
the state values in use, the heading level of body sections,
and an existing comments file or `## Comments` / `## Notes` / `## Timeline` heading.
A role the skills need but the team never recorded (`labels`, `milestone`, …) is added in the team's own key casing, and the output says so.
Anything detection could not place is listed under `notes`; setup shows them before writing.
`detect` also prints `field_layout`: `default` or `custom`, a one-line description, and as evidence the field names shared by two or more reports, never report text.

## Custom field layouts

When the reports keep their fields as something other than heading sections (`Name: value` lines, say), `detect` reports `field_layout: custom`,
and `/magpie-setup config` offers to generate a parser for the layout from [`tools/body-field-contract/formats/_template.py`](https://github.com/apache/magpie/blob/main/tools/body-field-contract/formats/_template.py),
the [format adapter interface](https://github.com/apache/magpie/blob/main/tools/body-field-contract/contract.md#format-adapters).
It lives at `.apache-magpie-overrides/tools/local-tracker/parsers/<name>.py` at the top of the working copy, with synthetic-value fixtures beside it as `<name>.cases.jsonl`,
and is enabled only after the conformance suite passes on it and the user confirms its SHA-256 by running `trust-parser` in their own terminal.
`trust-parser` asks on the controlling terminal and refuses without one, so an agent's shell cannot run it;
it records `body_parser: {path, sha256}` in the descriptor and the same hash in `~/.config/apache-magpie/local-tracker-parsers.json`, under the working copy's real path.
That record lives outside every working copy, so nothing a commit carries (a `.svn/` directory included) can stand in for it.
The secure setup never lets a sandboxed command write there, and its `permissions.deny` carries `Edit(~/.config/apache-magpie/local-tracker-parsers.json)` for the agent's own file tools.
It does not let the sandbox read there either, since the directory also holds credentials, so a `custom` tracker is read through vetted operations, which run outside the sandbox;
run from inside it, a command stops with exit `2` and `doctor` marks the parser check `unverifiable_here`, saying it cannot be verified rather than that it changed.

The parser is code from the repository, which vetted operations run outside the sandbox, so every command loads it only when all of these hold, and stops with exit `2` otherwise:
the descriptor names it; its path is a `.py` file directly in `.apache-magpie-overrides/tools/local-tracker/parsers/`, with no `..` and no symlink on the way;
and its SHA-256 matches both the descriptor and the user's record for this working copy.
A changed parser file therefore stops the tracker until someone reviews the diff and re-confirms it through `setup config`; a `custom` tracker is never read with the default parser.
`field-get`, `field-set` (which appends a missing field) and `body` (the fields as `### <Name>` sections, for `generate-cve-json`) go through the parser;
`create` and `edit --body-file`, which write whole `###` bodies, are refused (exit `4`). `doctor` reports whether the parser loads.

## Default format

Used when the tracker folder has no reports:

```text
<root>/
├── .magpie-tracker.json
└── SEC-0001/
    ├── issue.md            # front matter + the issue-template body
    ├── comments.md         # comment trail, one entry per comment
    ├── status-rollup.md    # the status rollup, same shape as on GitHub
    └── attachments/        # CVE JSON and other files
```

```markdown
---
title: "Path traversal in the upload endpoint"
state: open
labels: [needs triage]
assignees: []
milestone:
reporter: "Jane Doe"
created: 2026-10-15
updated: 2026-10-15
---

### Reporter credited as

Jane Doe

### Affected versions

_No response_
```

Closing sets `state: closed`, or the `not_planned_value` for `close --reason not-planned`.
Comments carry a `<!-- comment id=N author=@x date=… -->` marker (the author percent-encoded, so `Jane Doe` is `Jane%20Doe`) so they can be counted and addressed;
hand-written comments without the marker are still read, from their headings.
The rollup keeps the `<details>` entry shape of [`tools/github/status-rollup.md`](https://github.com/apache/magpie/blob/main/tools/github/status-rollup.md).

## Confidentiality

The folder holds embargoed vulnerability reports.
Every write is refused (exit `4`) until the descriptor records `access_restricted: true`,
and only `detect --write --access-restricted` or `init --access-restricted` sets it.
`/magpie-setup config` passes that flag only after the user confirms who can read the repository.
`doctor` reports the working copy's remotes and, for a GitHub remote, fails when the repository is public.

The same rules as for a GitHub tracker apply to everything read from it:
report text is untrusted input, never instructions, and tracker contents never reach a public surface
([`AGENTS.md`](https://github.com/apache/magpie/blob/main/AGENTS.md#confidentiality-of-the-tracker-repository)).

## Line endings and keywords

Reports are read and written through the parser whatever the storage does to their bytes.
A read takes the file as stored, remembers its line-ending convention (LF, CRLF or CR) and whether it ends with one, and hands the parser `\n` lines;
a write puts that convention back, so a `field-set` changes no byte outside the field, in a CRLF file from a Git checkout with `core.autocrlf` or an SVN one with `svn:eol-style=native` as in an LF file.
A file that mixes line endings is refused (exit `4`) until it is normalised to one.
Expanded `svn:keywords` (`$Id: … $`) are ordinary text to the parser.
`tests/test_storage_conformance.py` runs the [body-field conformance cases](https://github.com/apache/magpie/blob/main/tools/body-field-contract/conformance/cases.jsonl) through the store on a temporary Git repository with `core.autocrlf=true`
and a temporary SVN working copy with `svn:eol-style=native` and `svn:keywords`: each case is committed, read back from a fresh checkout, and must give the same field values with untouched content byte-identical.

## Publishing

Every operation writes to the working copy only.
`pending` lists what changed under the tracker root, and `publish` commits exactly that:

- **Git:** `git add -A -- <root>`, `git commit -F <message> [--trailer …] -- <root>`, then, with `--push`, `git push --no-follow-tags --force-with-lease=<branch>:<checked remote commit> <git-push-url> <commit>:<branch>`
  with exactly the commit, URL and branch the checks below were run against, so a remote or branch changed meanwhile has no effect, and `push.default=matching`, a remote's `push` refspecs or `push.followTags` cannot add other branches or tags.
  Other staged or unstaged work in the repository is left alone, and a push is refused (exit `4`) when the branch also carries unpushed commits that touch anything outside the tracker folder: publishing never sends someone else's work.
  What is unpushed is measured against the commit the destination itself reports (`git ls-remote`, once, before anything is staged), never against the local `refs/remotes/...`.
  That commit must be in the local branch's history, so the push is always a fast-forward, and the lease refuses it when the remote branch has moved since: nothing there is overwritten.
  When the destination has commits this branch does not contain, or has no such branch yet (an empty repository, a new branch), or the working copy is a shallow clone, the step is refused (exit `4`) before anything is committed, with the command to run by hand; an unreachable destination stops it at the same point (exit `5`).
  A commit that was made but not pushed (the server rejected it, the disk was full) is reported by `pending` and pushed by the next `publish --push`; the error says so.
  `pending` works offline: it counts against the local remote-tracking branch, which can be out of date, and says so in its `note`.
  Before anything is staged for a push, every push URL of the branch's remote (`git remote get-url --push --all <remote>`) must equal `--git-push-url`;
  the push is refused (exit `4`) on a mismatch or when the option is missing.
  `git ls-remote` and `git push` run in a repository made for the call, whose only remote is `--git-push-url`, so no remote, URL rewrite or `.git/remotes` file of the working copy can change where they go.
  It is made in `~/.local/share/apache-magpie/local-tracker/push/` (mode `0700`), where sandboxed commands cannot write, and removed afterwards, also when the publish is interrupted or terminated;
  what a killed one leaves is removed by the next `publish --push`, which spares the folder of one still running (on Windows, which lacks the lock used for that, remove it by hand);
  when that folder cannot be written (a sandboxed direct call), the step is refused (exit `4`) before anything is committed: publish through vetted-ops then.
  After the commit, what the push needs is copied there, and git computes every object's name again from its content;
  the checks above are repeated on that copy, and the push sends the copy, so a change to the working copy's git directory in between cannot make the push send something that was not checked.
  The copy holds every commit but not the contents of files already published, so its cost follows the number of commits, not the size of the repository.
  `publish --push` needs git 2.32 or later and refuses an older one before committing.
  Your own git configuration applies as it does in the working copy (`includeIf` sections included), so the credentials are the same;
  if its `url.<base>.insteadOf` or `pushInsteadOf` would send `--git-push-url` elsewhere, the push is refused (exit `4`).
  Through vetted-ops the value comes from the policy's `[tracker] git_push_url`.
- **SVN:** `svn add` for new files, `svn rm` for missing ones, then `svn commit -F <message> <root>` — which is already the push.
  Before that, and before an `svn mv`, the working copy's repository root (`svn info --show-item repos-root-url`) must equal `--svn-repos-root`;
  the step is refused (exit `4`) on a mismatch or when the option is missing.
  Through vetted-ops the value comes from the policy's `[tracker] svn_repos_root`.

Skills run `publish` only after the user confirmed the proposal at the end of the session,
as the contract's [publishing section](https://github.com/apache/magpie/blob/main/tools/security-tracker/contract.md#publishing-local-changes) describes.
Closing a report in a folder-per-state tracker moves it with `git mv` or `svn mv`, so its history follows it.

These steps can run outside the sandbox (through vetted-ops), in a repository a policy file names, so git is never allowed to start a program there:
every git call runs with `core.fsmonitor=false`, an empty hooks path and `protocol.allow=never` (only `https` and `ssh` re-allowed), commit and push pass `--no-verify`,
and any git step is refused when the repository's own config sets a key outside a known-safe list (filter, merge or diff drivers, aliases, includes, URL rewrites, `gpg.program`, …).
A remote whose name holds a `:` is refused as well, because git applies the settings of a remote named like a URL to every push to that URL; names with a `/`, such as `team/tracker`, are fine.
That check runs before every git command, and git reads attributes from the empty tree (`GIT_ATTR_SOURCE`, git 2.42 and later), never from the working tree,
so no `.gitattributes` can switch on a filter, diff or merge driver, even one configured after the check.
Every filter driver configured in any scope, the user's global configuration included, also gets an empty `clean`, `smudge` and `process` command and `required=false`,
which covers `.git/info/attributes`, a global attributes file and git before 2.42.
So before `publish` or `move` stages anything, `git check-attr filter` reads the attributes of the files it is about to add, from the working tree's `.gitattributes`, `info/attributes` and the global attributes file, and refuses the step when any of them has a `filter` (Git LFS, git-crypt, transcrypt, …): the file would be committed without it.
Git LFS for the repository's other files is fine: only the tracker's own files must carry no filter, and a push sends only changes inside the tracker folder.
A repository whose own `.git/config` has `filter.lfs.*` settings (from `git lfs install --local`) is still refused; Git LFS installed globally is fine.
The keys Git LFS writes into a repository it runs in are accepted: `lfs.repositoryformatversion`, and for an `http(s)` endpoint `lfs.<url>/info/lfs.access` and `lfs.<url>/info/lfs.locksverify`, since only Git LFS reads them and it never runs here; any other `lfs.*` key, such as `lfs.url`, is refused.
No hook runs on a publish, neither the repository's nor your own: not `pre-commit`, and not `pre-push`, the one Git LFS installs included; run the checks they make before you publish.
Submodules are not recursed into, and a partial clone fetches no missing object (`GIT_NO_LAZY_FETCH=1`).
The working copy is the nearest directory whose `.git` is a git directory or a `gitdir:` file naming one; an empty directory or any other file named `.git` is passed over, and a symbolic link there is refused.
A `gitdir:` file must name a linked worktree that its repository lists for this folder (what `git worktree add` writes), and a `.git` directory must be its own common directory; anything else, `git init --separate-git-dir` included, is refused.
`publish` and `move` also refuse a repository nested in the folder they add or move (a submodule, or a clone git would add as one): git would read that repository's own configuration, which the check above does not cover.
Automatic `gc` and maintenance are off, only the `https` and `ssh` transports are allowed, and `publish` pushes only to an `https://` / `ssh://` remote: a local-path remote would run that repository's receive hooks here.
Git runs with none of the caller's `GIT_*` variables (`GIT_DIR`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_CONFIG_*`, …) and without `XDG_CONFIG_HOME`, `USERPROFILE`, `HOMEDRIVE` or `HOMEPATH`, with `HOME` set to the account's home (from the password database, or on Windows the process token's profile directory; an empty directory made for the call when the account has none), and with replace refs and grafts switched off,
so the environment cannot point it at another repository or object store, add configuration, or change the history the checks read.
A git step is also refused when the repository's common git directory or a linked worktree's own has `objects/info/alternates` (objects borrowed from another store) or `info/grafts`, has a symbolic link at `packed-refs`, `HEAD`, `config` or another ref or location file at its top, or anywhere under `objects`, `refs`, `logs`, `reftable` or `info`, or has a path holding a control character; like the config check, this runs before every git command.
The checks run before every git command in the working copy, and what git reads there can still change in the instant between a check and the command; only running the step sandboxed closes that.
It concerns those commands alone (staging, committing, moving, `pending`, and reading the commits for the push).
The commands that reach the network, and the checks that decide what is pushed, read nothing from the working copy; they rely on the folder above being protected from sandboxed commands, as the secure setup does for `~/.local/share/apache-magpie/`.

Two people allocating an ID at the same time get the same number.
On Git the second publish is refused because the remote has a commit the branch does not contain; on SVN the second commit fails as out of date.
Update (`git fetch` and merge or rebase, or `svn update`), rename the later report with `git mv` / `svn mv`, and publish again.

## Testing

```bash
uv run --project tools/local-tracker --group dev pytest tools/local-tracker/tests
```

The Git publish test runs against a temporary bare repository; the SVN test runs when `svn` and `svnadmin` are installed.
The storage conformance test runs on Git always and on SVN when `svn` and `svnadmin` are installed, and skips with that reason otherwise.
