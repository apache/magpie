<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [`security-management`](#security-management)
  - [Prerequisites](#prerequisites)
  - [How to use](#how-to-use)
  - [Shared rules](#shared-rules)
  - [Commands](#commands)
    - [`issue-import`](#issue-import)
    - [`issue-import-from-pr`](#issue-import-from-pr)
    - [`issue-import-from-md`](#issue-import-from-md)
    - [`issue-import-via-forwarder`](#issue-import-via-forwarder)
    - [`issue-import-from-scan`](#issue-import-from-scan)
    - [`issue-triage`](#issue-triage)
    - [`issue-invalidate`](#issue-invalidate)
    - [`cve-allocate`](#cve-allocate)
    - [`unused-cve`](#unused-cve)
    - [`issue-deduplicate`](#issue-deduplicate)
    - [`issue-sync`](#issue-sync)
    - [`issue-fix`](#issue-fix)
  - [Tests](#tests)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `security-management`

**Capability:** substrate:analytics

**Harness:** agnostic

The deterministic core of the `security-*` skills.
Each skill family is a subcommand: [`security-issue-import`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-import/SKILL.md) (`issue-import`),
[`security-issue-import-from-pr`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-import-from-pr/SKILL.md) (`issue-import-from-pr`)
[`security-issue-import-from-md`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-import-from-md/SKILL.md) (`issue-import-from-md`)
[`security-issue-import-via-forwarder`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-import-via-forwarder/SKILL.md) (`issue-import-via-forwarder`)
[`security-issue-import-from-scan`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-import-from-scan/SKILL.md) (`issue-import-from-scan`)
[`security-issue-triage`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-triage/SKILL.md) (`issue-triage`),
[`security-issue-invalidate`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-invalidate/SKILL.md) (`issue-invalidate`),
[`security-cve-allocate`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/cve-allocate/SKILL.md) (`cve-allocate`),
[`security-issue-deduplicate`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-deduplicate/SKILL.md) (`issue-deduplicate`),
[`security-issue-sync`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-sync/SKILL.md) (`issue-sync`)
and [`security-issue-fix`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-fix/SKILL.md) (`issue-fix`).
The tool takes what the agent saved — search results, the redacted report text, the confirmed plan — and decides or renders everything rule-shaped:
the Step 1 pre-filter, the batched `threadId` dedup, the forwarder pre-screen, the tracker body and its defanged report block, the rollup entry, the rejections-ledger record,
the fix-already-public reply, the receipt-draft matrix, the confirmation-reply grammar and the recap.
The agent keeps the judgement: classification, field extraction, third-party PII identification, fuzzy duplicates, prior rejections, canned-response choice and injection flagging.

**It runs nothing.**
No command invokes `gh`, a mail backend, `pii-redact` or `pii-reveal`, posts, drafts or touches the network.
The one subprocess is `issue-import-from-scan open-archive`, which runs the local `gpg` binary to decrypt a scanner's archive, offline, under a throwaway `GNUPGHOME`; nothing from the archive is ever run.
Report text arrives already redacted, and redaction tokens (`N-…`, `E-…`) pass through unchanged.
A render that would emit something the skill must refuse (a malformed report body, a rollup label holding `<`, `>` or `·`, a ledger record missing a key)
exits `2` with `{"ok": false, "refused": "<why>"}`.

## Prerequisites

- **Runtime:** Python 3.14+, stdlib only; run with `uvx --from <framework>/tools/security-management`.
  `uvx` keeps its environment in uv's cache and writes nothing into the project directory,
  so it also works when `<framework>` is a read-only copy such as the plugin install.
  It imports three stdlib-only workspace members instead of copying their rules:
  [`github-body-field`](../github-body-field/README.md) (what a `### Field` section is) and
  [`generate-cve-json`](../cve-tool-vulnogram/generate-cve-json/README.md) (the bot/AI credit policy) and
  [`magpie-vcs`](../vcs/README.md) (the embargo scrub of public text).
- **CLIs:** `gpg` (GnuPG 2.x), for `issue-import-from-scan open-archive` only.
- **Credentials / auth:** None.
- **Network:** None.

## How to use

Untrusted text reaches the tool only through a file the agent wrote with its Write tool, never through argv:

```bash
uvx --from <framework>/tools/security-management security-management issue-import render-body \
  --input <scratch>/body-<threadId>.json
```

Every command prints one JSON object; rendered text is in its `text` field.

## Shared rules

`security_management.shared` holds what every import skill applies; it has no CLI of its own.

| Module | Rule |
|---|---|
| `body` | `markdown_block` (the default `report_block` format): the report as readable markdown — `#`–`###` headings (also behind `>` / list markers) raised to `####`, setext `===` / `---` underlines escaped, every HTML opener and `![image](https://github.com/apache/magpie/blob/main/tools/security-management/…)` outside fenced code defused (inline code included), `$` math escaped, GitHub alert markers (`> [!…]`) escaped, math / diagram fences opened as `text`, link reference definitions (also in list items or with a continued label) escaped to visible text, character references' `&` escaped, glyphless characters (format, bidi, variation selectors, fillers) shown as `[U+XXXX]`, bare `#NNN`, `GH-NNN` and `@`-mentions wrapped as inline code outside code spans (broken with a word joiner instead where span boundaries are uncertain), code in a column-0 fence byte-exact except a `###` / `<!--` line (leading `\\`), an indented or nested fence broken so its lines are escaped as prose, an indented code block (after a blank line or a line ending in `:`) turned into a column-0 fence with a guessed language (`python`, `json`, `shell`, `text`), an unclosed fence closed at the end; `DATA_NOTE` is the `[!NOTE]` the import puts above it. `inert_block` (`description_format: inert`): the report text, line breaks normalised (other `splitlines` breaks refused), byte-exact inside a fence (except a line that would end a field under the body-field contract — `###` then a space, a tab or nothing, at column 0 or behind `>`, list markers or indent, whatever the name — or that starts with `<!--`, which gains a leading `\\` and is listed in `escaped_lines`) with info string `text` one backtick longer than its longest backtick run (at least three), so nothing in it renders and no line of it can close the block. `short_field`: a short field with headings demoted, every HTML opener escaped, images and active HTML defused, fence lines escaped. `verify`: the rendered body through github-body-field's `normalise` — exactly the template fields once each, nothing to decide, nothing to rewrite. `render`: one `### <heading>` per field role, headings from `tracker.body_fields`, empty fields `_No response_`, `Severity` `Unknown`, the injection callout only when the model sets it. |
| `rollup` | Entry bodies at column 0, one-line values, the action label refused when it holds `<`, `>` or `·`, and handed back shell-quoted. |
| `refs` | `bare_refs` / `linkify` for `#NNN` and `owner/repo#NNN` outside code spans (any backtick run), fences, links, autolinks and URLs, ported from `pr-management`'s `_BARE_REF`; `tracker_link` for a GitHub, Jira or local-files reference. |
| `titles` | `strip_mail_prefixes`, `strip_pr_title`, `md_title`. |
| `recipients` | `security_cc`: the security CC and private-list Bcc of every draft, each key from the first layer that declares it. |
| `drafting` | `choose`: Gmail or Maildir (the person over the project), then `backend`: `maildir` when configured, else `oauth_curl`, and `claude_ai_mcp` only without OAuth credentials and with no link in the body; `anchor`: what each backend attaches the draft by; `scan`: tracker references, the CVE-tool URL, bare references, re-opening phrases, CVSS and other ASF projects (when `organization` is `ASF`) in a composed reporter draft. The CVE-tool URL comes from `cve_tool_url`; a bare host is accepted, with `https://` assumed. |
| `grammar` | `parse_reply`: the confirmation grammar; anything unplaceable goes to `ambiguous_tokens` for the agent to ask back, conflicting dispositions hold their candidate out of every list, unscoped free text holds everything, and a negation confirms nothing. |
| `keyword` | The `tr -cd` allowlist for search keywords, read from a file, never starting with `-`. |
| `fields` | `read`: template fields of an existing tracker body through github-body-field (`normalise`, then `extract_field`); a field it will not decide on is `undecided`, never guessed or read as empty. |
| `threads` | `classify`: the *Security mailing list thread* field as an import path (archive URL, Gmail-only, PR or markdown sentinel, indeterminate), the primary thread by the `tools/gmail/threading.md` relay signals, and the root `Message-ID`. |
| `released` | `decide`: whether the affected code was ever in a final release, from the release tags and the per-tag evidence the agent gathered in the `<upstream>` clone; `verdict_of` checks a verdict another command is handed. `releases_capped: true` (a release list that may be cut off) never gives `never-released`. |
| `dispositions` | The six triage classes, the two proposal markers (`**Triage proposal**`, `**Proposed disposition: `) and `parse_time`. |
| `numbered` | `parse`: the numbered-proposal reply of `cve-allocate` and `issue-deduplicate` — `all`, a list (with a comment after a dash only when it names other items to hold them back), `cancel`; anything else is an edit, and nothing applies by default. |
| `rollup.notification_line` | The *Reporter notification* line (`notified`, `team_member`, `draft_pending` only once the draft is checked to be in Drafts, `omitted`). |
| `selectors` | `issue_numbers`: `N`, `#N, #M`, `#N-#M`, `owner/repo#N`, an issue URL, refusing another repository; the CVE token rule. |
| `shell` | `dq` / `w`, a copy of `release-management`'s. |
| `material` | The reporter-material (`<!-- apache-magpie: reporter-material v1 -->`) and scan-evidence (`<!-- apache-magpie: scan-evidence v1 -->`) tracker comments ([what goes in them](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/issue-import/attachments.md#reporter-material-comments)): the fixed untested / do-not-run / private-only warning, each item in its own `<details>` block inside a backtick fence one longer than its longest backtick run, every email address and each listed credential redacted, a `<!--` line escaped, a ZIP or tar archive and a saved `.eml` message opened in memory (never extracted: each member or attachment quoted or named; encrypted members and nested archives named), binary, non-UTF-8 and over-1-MiB files named instead of quoted, symlinks refused, and the material split across comments under 65,000 characters (an oversized item in numbered parts) so nothing is dropped. |

## Commands

### `issue-import`

| Command | Prints |
|---|---|
| `governance --config <security-intake-config.md>` | `reporter_acknowledgement_model`, `window_days`, `config_file_found`; `manual` / `90` when the file or the `disclosure_governance` block is absent, a `warnings` entry for a value outside the vocabulary. |
| `prefilter --threads F` | Per thread: `decision` (`keep` / `drop`), `rule` (1 GHSA relay, 2 CVE-tool bookkeeping, 3 anything else), `class`, `pretag`; `dropped` and `counts`. Every message must match rule 2 to drop; a missing subject or sender keeps; `named_thread_id` is never dropped. |
| `dedup-index --thread-ids F --issues F [--body-fields F] [--limit N]` | Match identifiers against a bounded, saved tracker issue-body index using the configured `mailing_thread` field. Returns matching issue summaries, `untracked` only when the index is complete, and `undecided`/`truncated` when a negative result is unsafe. Never prints private issue bodies. |
| `relay-prescreen --message F --forwarders F` | `invoke_subskill`: true only when one enabled adapter's `sender_pattern` AND `preamble_match` (first 400 characters) both match, or an adapter's pattern is unresolved or invalid; `partial` lists adapters where only one signal matched (not a relay, shown to the user). |
| `keyword --file F [--kind keywords\|email-local]` | `cleaned`, `empty`. |
| `title --input F` | `title`: the subject without its mail prefixes. |
| `versions --input F` | `value` for *Affected versions* from `stated` (an explicit range or version) and `tested[]`, with `products[]` names dropped: the stated range when it parses, else `<= <highest>` for several tested versions, the version itself for one, `_No response_` for none; `source`. Every value parses in `generate-cve-json`; exit `2` for a stated value that is not one range, or a token that is not a version. |
| `linkify --input F` | `text` with every bare reference linked into `repo`, and the `bare_refs` found. |
| `render-body --input F` | The body `text`, `sanitised_fields`, `fields` as github-body-field parses them, `fields_ok`, `extra_fields`, `reporter_credit_is_bot`, `bare_refs`; exit `2` with `malformed_indicator` for a stray line break, or when `verify` refuses the rendered body. |
| `render-rollup --input F` | `label`, `label_shell`, `text`: the import entry, with the receipt line for a draft, a bundle, a converged disposition or a suppression, and the malformed-body note. |
| `render-ledger --input F` | The `<!-- rejection v1 -->` record; values on one line, `archive` `unresolved (archive lag)` when not given. |
| `render-fix-public-reply --input F` | The thank-without-credit reply, `merged on` / `opened on` per PR, one PR or a list. |
| `check-draft --input F` | `body`: the reply with the `[Inline addition for this report]` label removed (the augmentation stays), the text to draft; `clean` and `hits` over it: a template marker (`[Inline addition …]`, `HERE … FOLLOWS`, a leading `TODO`, `[ALL CAPS SLOT]`, `<Placeholder>`), tracker reference, CVE-tool URL, bare reference, re-opening phrase, CVSS, other ASF projects when `organization` is `ASF`, the `private_list` in `to` / `cc`. |
| `ack-decision --input F` | `draft_created`, `draft_auto_ack_tagged`, `suppressed_reason`, `rollup_note`, `rollup_receipt`, `proposal_note`, `route`, `window_days` — the Step 7 item 4 matrix. |
| `render-recap --state F` | `issues_created` (`{number, url}` on GitHub, `{id, url}` on Jira and local-files, per `platform`), `drafts_waiting` (a shared draft once), `skipped` (full `owner/repo#NNN`), `cve_tool_bookkeeping_dropped` (pre-filtered included), `text`. |
| `render-material --input F --out-dir D` | Writes `<name>-<k>.md` (owner-only), one file per comment, from `kind` (`reporter` / `scan`), `source`, `thread_url`, `items` (`title` and one of `text`, `path` (read, never run), `eml` (a saved message: its attachments) or `binary`; `lang`, else guessed from the file name), `redact` (the non-trivial credentials, replaced like email addresses in the quoted text and in `source`, titles and file and member names) and `name`; prints `comments` (`path`, `chars`), `count`, `redacted` (`emails`, `credentials`), `unmatched_redactions`, `not_quoted` and `escaped_lines`, never the material. Exit `2` on bad input or a file that is not a regular file. |
| `parse-reply --input F` | `action`, `import_items`, `skip_items`, `reject_with_canned`, `reject_with_public_fix`, `edits`, `overrides`, `keep`, `non_import_confirmed`, `ambiguous_tokens`, `ambiguous_items`. |

### `issue-import-from-pr`

| Command | Prints |
|---|---|
| `parse-ref --ref R --upstream U` | `number` from `N`, `owner/repo#N` or the PR URL (trailing path ignored); exit `2` for another repository or free text. |
| `scope --files F --scope-config F` | `scope` (or `mixed_scope_blocker`), `stop`, `detection` (`matched`, `mixed`, `unresolved`, `disabled`), `overlapping`, `mixed_scopes`, `sub_packages` (also as `affected_providers`), `packages`, `files_counted`, `test_files_stripped` (any `tests/` segment), `unmatched`, `matched`. |
| `milestone-check --input F` | `exists` (exact match only), `near_matches`, `blocker`. |
| `title --input F` | `title` without conventional-commit prefix, skip-ci markers and trailing `(#N)`; `too_short` under 25 characters. |
| `render-body --input F` | The body `text`: imported-from note over the PR body as defanged markdown (`description_format: inert` for a plain-text block), the mailing-thread sentinel, *PR with the fix*, *Remediation developer* (`_No response_` for a bot, `remediation_developer_is_bot`); `sanitised_fields`, `fields_ok`, `bare_refs`; exit `2` with `malformed_indicator` for a PR body that does not pair. |
| `labels --input F` | `labels`: scope, `pr_open` / `pr_merged`, `security_marker` from `tracker.labels`; never `needs_triage`; `warnings` for a closed PR. |
| `render-rollup --input F` | `label`, `label_shell`, `text`: the first rollup entry, column 0. |
| `dup-query --pr N --tracker T [--hits F]` | The search `query` and `command`; with `--hits`, `hits` with links, `duplicate`, `truncated` at 30 and its `warning`. |
| `render-recap --input F` | The recap `text` and hand-off, `bare_refs`. |

### `issue-import-from-md`

| Command | Prints |
|---|---|
| `parse <file> --upstream U` | `findings[]` (`index`, `title`, `tracker_title`, `severity`, `category`, `repository`, `branch`, `date_created`, the section payloads, `has_*`, `warnings`), `warnings`, `total_findings`, `basename` (the file name without `.md`, every run of characters outside `A-Za-z0-9._-` replaced by `-`); exit `2` with `not-a-findings-file` without a `# ` heading, a `**Severity:**` line or a pair. |
| `keyword --file F [--tracker T]` | `cleaned`, `empty` and the single-quoted `search_command`. |
| `render-body --input F` | The body `text`: each section defanged markdown, or an inert block with `description_format: inert` (exit `2` on a stray line break or a body `verify` refuses), the field mapping, the Recommended-fix `<details>`; `sanitised_fields`, `fields_ok`, `reporter_credit_is_bot`, `bare_refs`. |
| `render-rollup --input F --k K --n N` | `label`, `label_shell`, `text`. |
| `render-proposal --input F` | The proposal table, default disposition and reply forms, duplicates linked. |
| `render-recap --input F` | The recap `text` and hand-off. |

### `issue-import-via-forwarder`

| Command | Prints |
|---|---|
| `preflight --forwarders F --message F --framework D` | `outcome` (`proceed`, `no-forwarder-config`, `abort` with exit `2`), `preflight_passed`, `error`, `note`; installed means a `tools/forwarder-relay/<name>/` directory or a `shipping` README row whose doc exists. |
| `detect --message F --forwarders F [--collaborators F]` | The first enabled adapter whose sender pattern AND preamble regex (first 400 characters) both match: `match`, `sub_skill_applied`, `preamble_snippet`, `sender_matched`, `collaborator_warning`, `adapters`, `partial_matches` (adapters where only one signal matched — not a relay); exit `2` on an unresolved pattern. |
| `credit-kind --input F` | `kind` (`tool` under the bot/AI policy, else the adapter's `kind_hints`, else `human`), `is_bot`, `credit_unknown`. |
| `first-name --input F` | `first_name` of a handle or display name; `null` (generic salutation) for an address. |
| `route --mode M [--milestone K] --adapter F` | `to_recipients` (first handle) and `fallback_recipients`, `addressing_block_emitted`, `question_mode`, `negative_space_suppressed` (a do-not-relay milestone in sync mode). |

### `issue-import-from-scan`

| Command | Prints |
|---|---|
| `parse-email --source F --out-dir D [--archive-dir D] [--attachments-dir D]` | Counts only: `findings`, `by_severity`, `not_security`, completeness `checks`, `attachments` (sha256, OpenPGP framing); with `--archive-dir`, an `archive` tally (`reports`, `missing_reports`, `patches`, `reproducer_files`, `other_reports`). The scan folder's `index.json` links each finding's, ordinary bug's and unlisted report's `report_md`, `patches` and `reproducers`, and lists the archive's reports for ids the mail does not list as findings or ordinary bugs in `other_reports`. |
| `open-archive --archive F --passphrase-file F --out-dir D [--max-bytes N] [--max-members N]` | Decrypts a passphrase-encrypted `.gpg` archive with `gpg` under a throwaway `GNUPGHOME`, the passphrase on a pipe, and unpacks it into the new folder `D` (owner-only, no execute bits): `archive_dir` (pass it to `--archive-dir`), `folder`, `members`, `files`, `bytes`, `sections`. Refuses an encrypted file over the cap before reading it, anything but session-key packets then one encrypted-data packet, a wrong passphrase or modified file (no `DECRYPTION_OKAY`), a plaintext that is not a tar archive, an absolute path, a `..` component, a link, a device or other special file, a member named like its marker, an extended tar header over 64 KiB (1 MiB in total), a corrupt compressed stream, and more members or bytes than the caps; nothing is unpacked until every member passed. |
| `discard-archive --dir D` | Deletes a folder `open-archive` wrote, and refuses any other. |
| `render-patch-comment --index F --finding ID --out-dir D [--verdict F]` | Writes `<id>.md`, the one private-tracker comment: an untested / do-not-run warning, the operator's triage verdict, then a folded `<details>` block each for the reproduction steps from `REPORT.md`, every reproducer file and every candidate patch (binary or non-UTF-8 ones listed, not quoted). The id may be a finding, an ordinary bug or an `other_reports` entry. Under 65,000 characters: larger items are cut at a line with a note, and those past the limit listed as omitted. Refuses a scan folder parsed without `--archive-dir`. |
| `bucket-action --bucket B` | `creates_tracker` (true only for `import-as-tracker`: Golden rule 3), `action` (`tracker`, `pr-or-skip`, `none`), `route`. |
| `render-report --findings F --buckets F [--title T]` | The report `text` (distribution line, a section per bucket, a row per finding; for several scans the outcome table, percentages and severity vs disposition), `distribution`, `trackers_possible`; a by-design, duplicate or already-fixed row without grounding is refused. |
| `report-store --source public\|private [--config F] [--title T --report F]` | The [report store](../report-store/README.md) `report_store.backend` names (`--config`: that block as JSON; unset, empty or `TODO` is `local`), its `visibility`, `publish` (false for `local`, and for a private source on any store but a `private` one: the report stays a local file, with `reason`), `scrub_required` (true for a `shareable-secret` store); for `gist` with `--title` and `--report`, the `argv` to run (`gh gist create`, never `--public`). An unknown backend, or a gist built for a private source, is refused. |
| `parse-decision --input F` | `action` (`apply`, `skip`, `cancel`, `ambiguous`), `confirmed` (each with its bucket's `creates_tracker` and `action`), `skipped`, `ambiguous_tokens`; an ambiguous reply holds everything. |
| `scrub --text F --tracker T [--allowed-cves F]` | `clean` and `hits` (`private-tracker-ref`, `cve-id`, `embargo-term`, `bare-ref`, with line); the text is never rewritten. |

### `issue-triage`

Every command takes `--input F`, a JSON file.

| Command | Prints |
|---|---|
| `selector` | `action` (`list_query`, `verbatim`, `cve_search`; `error` exits `2`), `issue_numbers`, `scope_label`, `cve_token`, `retriage`, `no_preflight`, `fast_track`, `explicit`, and the plain `gh` `command` (`--limit 1000`; `--retriage` drops the `needs triage` filter). |
| `queue` | `stop` (`empty`, `limit` at 1000, `ask` for a CVE on several trackers, `confirm` for `--retriage` over 50 unless `confirmed`), `echo`, `numbers`, and `batches` of at most 20 aliased issues (`query`, `file`, `command` as `-F query=@file`). |
| `preflight` | The four-rule skip over `trackers` or raw `responses`: `kept`, `skipped` (date, class, rule), `mail_checks` (rule 4 still to read), `explicit_notes`, `missing_numbers`, `all_skipped`, `disabled`. |
| `released` | `verdict` (`never-released`, `released`, `unknown`), `affected_releases`, `checked_releases`, `unchecked_releases`, `ignored_tags`, `release_tag_pattern`, and a fixed `rationale`. Only tags matching `release_tag_pattern` count (default `^v?\d+(\.\d+){1,2}$`, so release candidates do not); `never-released` needs every one checked with neither the path nor the commit present, any `true` is `released`, and a missing or `null` check, or no final release at all, is `unknown`. An invalid pattern, a non-boolean check, or a check with no path or commit to check exits `2`. |
| `precedent-signal` | `disposition_signal` from the rated precedents, `budget_exhausted`, `trust_boundary_load_bearing`, the *Direct precedent* `citations`. |
| `mentions` | `handles` (PR author, reviewer, topic owners, scope default only as fallback; cap 3; roster only; never the viewer), `dropped`, `routing_fallback`, `fallback_note`. |
| `render-proposal` | The comment `text` (markers, class line, severity, fix shape, class additions incl. the FIX-ALREADY-PUBLIC reply draft, action items, mention line, names scrubbed, references linked), `file`, `command`, `unlinked_cves`; refuses an unknown class, a CVSS severity, more than 3 handles or one off the roster, an INFO-ONLY heading not in the list, a PROBABLE-DUP without kept tracker. |
| `scrub` | `text` with bare display names as `@`-handles (outside code and URLs) and references linked, `replacements_made`, `linked_refs`. |
| `render-fast-track` | The `--fast-track` decision comment `text` (`**Triage decision (fast-tracked)**`, `**Decided disposition: <CLASS>.**`, reason, basis, why it was not held for discussion, the `sibling` skill to run next, the objection line), `file`, `command`, `unlinked_cves`; refuses VALID, FIX-ALREADY-PUBLIC or UNCERTAIN, an unaffirmed `checks` item, a precedent basis that is not STRONG, closed as another class or `trust_boundary_load_bearing` (INVALID needs `lowers_to_invalid`), a standing-decision quote not found verbatim in the model or canned-responses file, PROBABLE-DUP without a dedup match, and the handles `render-proposal` refuses. |
| `parse-reply` | `action` (`post`, `cancel`, `ambiguous`), `post_items`, `post_now`, `skip_items`, `edits`, `reclassifications`, `redraft_items`, `force_triage`, `fast_track`, `fast_track_now`, `ambiguous_tokens`, `ambiguous_items`; nothing posts by default. A `fast_track_items` candidate is fast-tracked only by its own `N:fast-track` (never by `all`), `N:propose` posts it as a proposal, and a fast-track of a non-candidate or one also skipped, proposed or re-classified is `ambiguous`. |
| `render-recap` | `distribution` (six keys), `trackers`, `next_steps` by class, `next_step_notes`, `skipped`, `sync_note`, `text`, `bare_refs`. |

### `issue-invalidate`

Every command takes `--input F`, a JSON file.

| Command | Prints |
|---|---|
| `selector` | `mode` (`single`, `bulk`, `proposed`), `numbers`, the close `reason` from a trailing `as <reason>` (`invalid` by default, `defense-in-depth`, `info-only`) and its `reason_source`, a `defense-in-depth` run's `did_mode` (`fix` or `close` after the reason, else `defense_in_depth_default`, else `fix`) and its `did_mode_source`, the `gh issue view` / `invalidate proposed` list `command`, and for bulk the aliased `batches` with thumbs-up reactions; another repository, an unknown reason or `proposed as …` exits `2`. |
| `consensus` | `agreed` (a roster member's latest proposal, INVALID, DEFENSE-IN-DEPTH or INFO-ONLY, with a thumbs-up or acknowledgement from another roster member, and the `reason` its `proposed_class` maps to, with `defense_in_depth_default` as a `defense-in-depth` one's `did_mode`), `awaiting` with the recap note, `stop` at the 1000 cap. |
| `hard-stops` | `verdict` (`proceed`, `noop`, `stop`, `escalate`, `probe`, `keep`, `ask`), `cve_id`, `message` from state, labels, the *CVE tool link* field, the generic CVE state and, for an `allocated` CVE, whether its ID may be [kept](#unused-cve). |
| `import-path` | `import_path`, `email_draft_step`, `thread_id` (field, else the rollup provenance), `thread_source`, `secondary_threads`, `root_message_id`, `reporter_credit`, `fix_pr` (the first PR URL of *PR with the fix*); an ambiguous field exits `2`. |
| `labels` | `reason`, `did_mode`, `outcome` (`close`; `fix`, which keeps the tracker open, adds no `wontfix` and removes only `needs triage`; `landed`, a `close` on a tracker with `pr merged` and a recorded `fix_pr`, which keeps `pr merged` and closes `completed`), `closes`, `close_reason`, `archive`, `labels_to_add` (the reason's `reason_labels` entry, else `invalid`; `defense-in-depth`, `wontfix`; `info-only`), `labels_to_remove` (needs triage, scope, `pr created` / `pr merged` when set), `security_issue_stays`, the vetted `issue-add-label` / `issue-remove-label` `commands`. |
| `board` | The introspection query `file` and `command`; given `items`, the vetted `board-archive-item` `command` or the *not on the board* note. |
| `draft-plan` | `action` (`skip`, `ask`, `surface_existing`, `blocked`, `create`), `notification_case`, and for a draft `to`, `cc`, `bcc` (from `security_bcc`), `subject` (`Re: <root subject>`), `backend`, `anchor`, `close_reason`, the `outcome` and its `canned_default`; the `private_list` as To or Cc blocks it; links without OAuth credentials exit `2`. |
| `check-draft` | `body`: the reply with the `[Inline addition for this report]` label removed, the text to draft; `clean` and `hits` over it: a template marker, tracker reference, CVE-tool URL, bare reference, re-opening phrase, CVSS, other ASF projects when `organization` is `ASF`, a duplicate's missing canonical CVE, the `private_list` in `to` / `cc`. |
| `render-close` | The brief closing comment `text`, naming the `reason`; with `fast_tracked: true` it cites the triage fast-track decision instead of a team consensus; a `fix` `outcome` records the disposition on a tracker that stays open, a `landed` one names the `fix_pr` (required). |
| `render-rollup` | `reason`, `outcome`, `label` (`Closed as <reason>`; *Defense-in-depth: hardening in progress (no CVE)* for `fix`, *Closed as defense-in-depth (hardening landed)* for `landed`), `label_shell`, `text` (at most 5 quotes, the canned link, exactly one Reporter-notification line), `quotes_dropped`, `needs_amend`, `bare_refs`; no notification case exits `2`. |
| `parse-reply` | `action` (`apply`, `apply_silent`, `replace_email_body`, `repick_canned`, `change_reason`, `cancel`, `ambiguous`), `email_body_override`, `canned_section_override`, `reason_override`, `did_mode_override` (`as: defense-in-depth close`). |
| `apply-plan` | The 6a-6g `steps` in order, with file paths and vetted-op commands (the rollup action label `Closed as <reason>`; the rollup and closing-comment body files under `workspace`, the policy's absolute vetted-ops workspace, which it requires), the `outcome`, and the label plan; a `fix` leaves out 6d and 6e (listed in `skipped`), a `landed` close uses the `completed` reason; with `keep_cve`, a first `6-cve` step gives up the CVE ID. |
| `batch-plan` | For bulk mode: `mode` (`single` with the apply `plans` when `approval` is `each` or one tracker is confirmed; `batch` for two or more with `batch` or `none`), the per-tracker `action_label`, `outcome`, `rollup_file`, `close_file` and label lists, and the `rollups` and `writes` manifests (`manifest_path`, `manifest`, `check`, `run`) whose entries run through `vetted-op-tracker-batch` or `-unprompted`; a missing board resolution, duplicate or malformed tracker number, or a batch over 200 entries exits `2`. |
| `render-recap` | The recap `text` with each tracker's reason, the *file the public hardening PR* next step for `defense-in-depth`, the hand-off line, `bare_refs`; a `fix` item stays open and hands off to `security-issue-fix`, a `landed` one is `closed - completed`. |

### `cve-allocate`

Every command takes `--input F`, a JSON file.

| Command | Prints |
|---|---|
| `selector` | `issue`, `cve_override`, `resume_step` (`4` with an override) and the Step 1 `commands`; a malformed CVE token, two CVE IDs, two trackers or another repository exits `2`. |
| `blockers` | `verdict` (`proceed`, `blocked`), `blockers`, `warnings` (`needs triage`, and a `never-released` release check with `explicit_confirmation`, only when no hard blocker fired), `soft_warnings` (an `unknown` release check), `affected_releases`, `existing_cve`, `already_wired`, `scope_label`; empty `scope_labels`, or a `released` that is not the `issue-triage released` output, exits `2`. The release check never blocks. |
| `preflight` | `path` (`api`, `recipe`, or `null` with the next check `command`), `reason`, `offer_setup`, `setup_command`. |
| `title` | `original_title`, `normalized_title`, `word_count`, `changed`, `over_strip_warning` (fewer than 3 words). |
| `recipe` | `path` (`api`, `recipe`, `relay`), `text`, the `cve-tool allocate` `command` with the title shell-quoted, `bare_refs`; an unanswered authorisation question exits `2`. |
| `allocate-result` | `next` (`step-4`, `stop`, `setup`, `check-records`, `recipe`), `cve_id`, `message`, `rerun_allocate` (true only after an expired token). |
| `cve` | `cve_id` and `record_url` from the user's paste-back; none, a malformed token or two IDs exit `2`. |
| `draft-plan` | `action` (`skip`, `ask`, `surface_existing`, `blocked`, `create`), `notification` (`omitted`, `team_member`, `notified`, `draft_pending`) and for a draft `to`, `cc`, `bcc` (from `security_bcc`), `subject`, `backend`, `anchor`, `secondary_threads`; the `private_list` as To or Cc blocks it. |
| `check-draft` | `clean` and `hits`: a missing CVE ID, the CVE-tool URL, a template marker, a tracker reference, a bare reference, CVSS, other ASF projects when `organization` is `ASF`, the `private_list` in `to` / `cc`. |
| `proposal` | The numbered `items` (5 only when a draft is created), `proposal_items_count`, the `cve_tool_link_value`, `notes`, `text`. |
| `render-rollup` | `label` (`CVE allocated (<CVE-ID>)`), `label_shell`, `text`, `needs_amend`, `bare_refs`; a draft id not checked against Drafts exits `2`. |
| `parse-reply` | `action` (`apply`, `cancel`, `edit`, `ambiguous`), `items_applied`, `items_skipped`. |
| `apply-plan` | The confirmed items' `steps` in order, with file paths and commands, per backend. |
| `render-recap` | The recap `text`, `bare_refs`. |

### `unused-cve`

Every command takes `--input F`, a JSON file. The rules are `shared.unused_cve`; the page is [`kept-cve.md`](https://github.com/apache/magpie/blob/main/plugins/magpie-security/skills/cve-allocate/kept-cve.md).

| Command | Prints |
|---|---|
| `decide` | `action` (`keep`, `retract`, `ask`, or `probe` with the state `command`) and its `reason`, from `cve_authority.unused_ids`, the record's state, whether the ID was `shared`, and the ledger issue. |
| `keep-plan` | The `files`, `ops` and `commands` that empty the tracker's field (or point it at `joined_cve`), remove its `cve allocated` label and post the `kept` record, in that order; anything but a `keep` decision exits `2`. |
| `pick` | `verdict` `find-ledger`, `read-ledger` or `probe` with the read to run next, then `reuse` (`assigned`, `given_up_by`, `resume`, and `reserve` for the rest of a batch) or `reserve`; `skipped` and `ignored` name what was passed over. |
| `claim` | The `used` record that takes an ID off the ledger; an ID that is not free or not `allocated` exits `2`. |
| `check-claim` | `won`: whether this tracker's `used` record was the first after the `kept` one. |

### `issue-deduplicate`

Every command takes `--input F`, a JSON file.

| Command | Prints |
|---|---|
| `selector` | `keep`, `drop` (kept first) and the two Step 1 reads; one tracker, three, a range or another repository exits `2`. |
| `classify` | `verdict` (`proceed`, `blocked`, `probe`), `blockers` (`scope_unclear`, `scope_mismatch`, `closed_tracker`, `already_duplicate`, `cve_on_drop`, `cve_public`, `drop_further_along`), `keep_cve`, `retract` (the dropped side's CVE) and `unused`, the [`decide`](#unused-cve) answer for it. |
| `fields` | Both sides' template fields (the CVE JSON attachment cut off), `has_cve_json_attachment`, labels, milestone, `cwe_conflict`, `severity_propagation_risk`; an undecided field exits `2`. |
| `merge-body` | The kept body rewritten field by field (`replace_field`), `changed_fields`, `blockers` (a CWE conflict), `scores_removed`, `severity_note`, `tool_credits`, `skipped_credits`; a missing headline, analysis or needed merged value exits `2`. |
| `render-rollup-kept`, `render-rollup-dropped` | `label`, `label_shell`, `text`, `needs_amend`, `bare_refs`. |
| `proposal` | The numbered `items` (7 only with two CVEs, `keep` or `retract` as `unused_action` says), `blocked`, `text`. |
| `parse-reply` | `action` (`apply`, `cancel`, `edit`, `ambiguous`), `items_applied`, `items_skipped`, `note`. |
| `apply-plan` | The confirmed items' `steps` in order, per backend; an open blocker or the same tracker twice exits `2`. |
| `batch-plan` | `mode` `batch`: items 1 to 5 of one or more merges as one vetted-ops `manifest`, the `files` to write, its `check` and `run`, what it `closes`, and item 6 and an item 7 that retracts to do `after`; an item 7 that keeps the ID is in the manifest, its texts in `kept_files`; `single` under the `each` policy, `none` when only 6 or 7 are confirmed. An open blocker, a tracker dropped twice or both kept and dropped, a file used twice or over 200 writes exits `2`. |
| `render-recap` | The recap `text`, `blockers`, `bare_refs`. |

### `issue-sync`

Every command takes `--input F`, a JSON file.

| Command | Prints |
|---|---|
| `selector` | `queries` (each with `id`, `kind`, `command`, `limit`), explicit `numbers`, `searched_cve_ids`, `no_preflight`; a malformed `CVE-…` token sets `error: invalid_cve_token` and searches nothing. |
| `resolve` | `resolved` (ascending; `rejections-ledger` dropped, closed `announced` cut to 90 days, a CVE kept only where its *CVE tool link* names it), `explicit`, `title_matches` to confirm, `warnings` for a capped list, the `echo`. |
| `preflight-query` | One aliased GraphQL read per 50 trackers: `file`, `query`, `command`. |
| `preflight` | Per tracker `decision` and `rule`, `dispatched`, `urgent`, `skipped`, the *Pre-flight skipped* text; explicit trackers and `--no-preflight` are never skipped. `users_list_checks` lists the trackers the `fix released` rule skipped, to search on `<users-list>`; given the accepted hits as `announced_on_users_list` (`{<issue>: <archive-url>}`), each is dispatched instead with the rule `announcement_already_sent` and its `announcement_url`, and listed in `closeout`. |
| `bucket` | `cve_affecting`, `non_cve_affecting`, `walk_order`, `review_ready_push` and its bucket; a report with `defense_in_depth: true` is never CVE-affecting. |
| `parse-bulk-reply` | `action` (`apply`, `force_sync`, `cancel`, `none`, `ambiguous`), `apply` per tracker, `edits`, `force_sync`, `skip`, and `summary` (`draft` only after `all` or an explicit `summary`, else `skip`; null with no summary in the proposal); an empty reply is `ambiguous`. |
| `nudge-summary` | `stage` (`preview`, or `final` with Step 4b's `collapsed`: the collapse is kept, only applied values are read), `nudge_candidates` (a `pending_team_question` at least `nudge_after_days` old, default 7), `collapse` (at least `nudge_summary_threshold`, default 5, `off` never), `collapsed` or `per_tracker_nudges`, and when collapsed the plain-text `draft` (`to` the private `security_list` only, a public list or a missing one exits `2`; `subject`, `body` in six groups with each tracker's scrubbed title over its own URL, opened by a *Decisions needed by* block per `pending_team_question.deadline` with its `default` (both or neither, else exit `2`), a `needs triage` tracker with an agreed `disposition`, a fix PR or a post-triage label grouped by that state (a reported `issue_url` only when it is the tracker's; pre-flight-skipped trackers come from `preflight_trackers`; with `fix_pr_reviews` (`[{pr, tracker, outcome, note}]`, the bulk chain's reviewed fix PRs: a GitHub pull-request URL, an issue number, `approved` / `changes requested` / `commented` / `not reviewed`, anything else exits `2`) a seventh group lists each PR under its tracker; with `fast_tracked` (`[{tracker, class, basis, precedents}]`, the chain's fast-tracked triage decisions: a fast-track class, an issue number, a non-empty basis, anything else exits `2`) a *Decided by fast-track* block opens the body; open `defense-in-depth` trackers list under *Hardening in progress*), `new_thread`, the Guardrails `clean` / `violations`); given the created `draft` id, the `recap_line`. Handles in `user.do_not_ping` (`user`: the `security_issue_sync` block of the personal `user.md`, the only place it is read) are never named, with no trace in the body. |
| `parse-reply` | The single-tracker form through `shared.numbered`. |
| `check` | `clean` and `violations` (`surface`, `guardrail`, `evidence`, plus a configuration `hint` when an unmasked ASF name belongs to an `own_packages` entry) for reporter CVSS, other ASF projects when `organization` is `ASF` (not a name in `own_names`, nor one inside an `own_packages` identifier, as `<Name> <part>` of it, or in an exact case-insensitive `own_integration_names` phrase), bare CVE IDs or the CVE-tool URL in an email, bare `#NNN`, the `private_list` in an email surface's `to` / `cc`, and a template marker left in an email surface. An integration alias must name exactly one ASF project using the detector's case rules and have some declared `own_packages` entry that names the project. After removing that name (with optional `Apache`), every remaining space- or hyphen-separated word must be one or more of provider(s), hook(s), operator(s), sensor(s), plugin(s), integration(s), adapter(s), extension(s), trigger(s), transfer(s), backend(s), or executor(s); surrounding punctuation is ignored. Possessive aliases are refused. An adopter whose own package is a client wrapper can use the existing `own_packages`-derived `<Name> <package part>` rule. Aliases for a project already in `own_names` are ignored, while malformed aliases exit `2`. With the key absent or an empty list, behavior is unchanged. |
| `security-cc` | `security_cc`, `cc_fallback`, `warning` and `warning_text`, `draft_blocked`, `cc`, `bcc` (the `private_list` when there is no dedicated security list and `security_inbox.bcc_private_list` is true; never in `cc`), `private_list`, `search_list`, through the project / organization / framework layers. |
| `draft-backend` | `backend` (`maildir`, `oauth_curl`, `claude_ai_mcp`), `decided_by` (`user.md`, `project.md`, `default`); no credential with links in the body exits `2`. |
| `ghsa-route` | `access_tier`, `action` (`direct-write`, `api-post`, `relay-draft`, `browser-paste`), `channel`, for a reporter reply through the comments API its `visibility` and `claims_reply_posted_on` (`201`), and for an admin hand-off the draft tool, addressee, thread, rollup marker and three parts. |
| `ghsa-fields` | The minimal advisory `patch` (`cve_id`, `severity`, `cwe_ids`, `vulnerabilities`, `credits`, `summary`, and with `resolution` the *Resolution* block in `description`) with `changes` and `skipped`; `conflicts`, `drift`, `tracker_proposals` (advisory values for empty tracker fields, never severity), `observed`, `bots_not_credited`; never `state` or collaborators. |
| `ghsa-backfill` | One `ghsa-fields` plan per advisory that needs a change, a conflict or a tracker proposal (`plans`), the `unchanged` advisories, and the `refused` ones. |
| `ghsa-mirror` | The two-way comment sync: `to_tracker` (every advisory comment, copied with an idempotent marker; `create` or `update`) and `to_advisory` (only team comments marked `To reporter:` or `<!-- to-reporter -->`; `create` or `update`), `ignored_marked`, `in_sync`. |
| `ghsa-discussion` | The advisory comments new or edited since `last_seen_at`, each with `role` (`reporter`, `team` — the tracker collaborator roster only — or `other`) and `body` for the team or `body_untrusted` otherwise; `new_from_reporter`, `awaiting_team_reply`, `next_seen_at`, `marker_changed`. |
| `push-decision` | `action` (`skip`, `block`, `hand-off`, `push`, `pending` with the `next` command or gate), `gate_failed`, `handoff_variant`, `state_advance`, `recap_blocker`. |
| `issue-body` | `body`: the saved issue's body (`issue_file`, from the vetted `issue-view --save`) without its embedded CVE JSON block, every other byte kept; `cve_json_present`, `cve_json_removed`, `cve_json_id`, `cve_json_chars`, and a `note` when malformed markers keep the body whole. |
| `disclosure` | `issue_age_days`, `overdue_for_disclosure`, `approaching_window_end`, `grace_period_expired`, `distributor_notify_pending`, `expected_disclosure_by`. |
| `staleness` | `stale` and `days`: the team's latest message older than the timeout with no reporter reply since. |
| `closed-announced` | `cve_org` (`notify`, `already_notified`, `wait`, `blocker`, `retry`, `skip`), `security_pages_reminder_pending`, `advisory_records` and its next step (in pull-request mode also `find_pr`, `check_pr`, `retry_pr_lookup`, `record_pr`, `pr_open`, `pr_merged`, `pr_closed`, with `records_pr_url`; once cve.org lists a recorded CVE, `recheck`, then from the caller's `site_recheck` (`unchanged`, `differs`, `unverified`, `failed`) `recheck_unchanged` (post the closing comment), `refresh` (with `refresh_attempt`), `recheck_unverified` (a blocker) or `retry_recheck`; a refresh comment's pull request is followed through `check_refresh_pr`, `refresh_pr_open`, `refresh_pr_merged`, `retry_refresh_lookup`, or `refresh` again with `refresh_pr_closed_url` when it closed unmerged; an `advisory-records-recheck v1` or `advisory-records-refresh-merged v1` comment makes it `done`), `blockers`. The state markers count only in comments whose `authorAssociation` is `OWNER` / `COLLABORATOR` or whose author is in `collaborators` (a GitHub `{login}`, a REST `user`, or a plain name), plus the local-files rollup (`kind: rollup`). |
| `release-vote` | `release_vote_in_progress` and `release_vote_thread_url` for an open `[VOTE]` matching the fix-PR milestone. |
| `hardening` | For an open `defense-in-depth` tracker: `defense_in_depth`, `process_step`, `label_add` / `label_remove` (`pr created` while the fix PR is open, `pr merged` once merged), `pr_with_fix`, `six_field_check` (always `false`), the `forbidden_steps` (no CVE, release or release-manager step) and the `next_step` (the landed close after the merge); any other tracker gets `defense_in_depth: false`. |
| `advisory-archive` | `accepted` and `reasons` for a candidate *Public advisory URL*: the thread must be on `advisory_list`, its root subject `<CVE-ID>: <description>` (no `Re:` / `Fwd:`), its root sender (`thread.from`) in `authorized_senders`, the URL under `mail_archive_url`; a missing `mail_archive_url` or `authorized_senders` rejects; `requires_confirmation` is always true, since the sender is the archived `From:` header and is not verified. |
| `render-recap` | The recap `text`, `bare_refs`, and `model_update_offer` (`offer`, `reason`, `decisions`, `waiting`): given `decisions` (`{issue, disposition, announced}`) with a VALID, DEFENSE-IN-DEPTH, INVALID, INFO-ONLY or duplicate disposition, the recap closes with an offer of `security-model-update` over the decisions since the model's last revision, listing the VALID trackers not yet `announced` as waiting for the published announcement; withheld when `declined` is true or `user.suggest_model_update` is false. |
| `model-update-offer` | The same offer alone for the bulk-mode recap: `offer`, `reason`, `decisions`, `waiting`, `lines`, `text` (empty when withheld), `bare_refs`. |

### `issue-fix`

Every command takes `--input F`, a JSON file.

| Command | Prints |
|---|---|
| `flow` | `flow` (`pull-request`, `patch-then-commit`, `stop`), `follow_subversion_flow`, `open_pr`, from `magpie-vcs fix-flow`'s exit and JSON. |
| `scrub` | Per surface (`branch`, `title`, `body`, `commit_message`, `newsfragment`, `comment`) `valid`, `terms` and `hits`; `clean`, `forbidden_terms_found`; for a newsfragment `include_newsfragment` (false) and `security_framing_violation`. |
| `backport` | `backport_needed` and `backport_labels` for the milestone against the next main release, plus confirmed extra lines. |
| `parse-reply` | The plan confirmation (items 1–7) through `shared.numbered`. |
| `tracker-plan` | Step 10: `kind` (`cve` or `defense-in-depth`), `cve_steps`, `milestone` (`required` / `optional`), `rollup_cve_reference`, the CVE steps to `skip` and the `target_labels`; `defense-in-depth` with `cve allocated` exits `2`. |
| `review-plan` | `run`, `skip_notice` (`silent`, `one-line`), the title and body file passed, and the `adversarial-review` command. |
| `svn-share` | The three private proposals, `attach_via`, `public_surface_used` (false), `next` (`stop-await-review`). |
| `svn-gate` | `action` (`ask`, `stop`, `run-propose-commit`, `revise`, `await-confirmation`), the prefixed commands; a `commit` / `new-branch` without `--scrub` exits `2`. |
| `render-recap` | The recap `text`, `bare_refs`; with `defense_in_depth` the default next step names the landed close. |

## Tests

```bash
uv run --directory tools/security-management pytest -q
```

The cases of the retired model-graded `security-issue-import` suites `step-0-preflight`, `step-6-confirm` and `step-7-apply`
are pytest cases named after each former case, in `tests/test_issue_import.py` and `tests/test_grammar.py`.
The cases of `security-issue-import-from-pr/step-2-scope-detection` are in `tests/test_issue_import_from_pr.py`,
those of `security-issue-import-from-md/step-1-parse-findings` (cases 1–3) and `step-2-duplicate-guard` (case 1) in `tests/test_issue_import_from_md.py`,
and those of `security-issue-import-via-forwarder/step-0-preflight`, `step-1-detect-adapter` (cases 1, 2, 3, 6) and `step-3-route-drafts` in `tests/test_issue_import_via_forwarder.py`.
`tests/test_issue_import_from_scan.py` pins the `security-issue-import-from-scan` bucket rule the `step-c-bucket` model eval grades.
`tests/test_issue_triage.py` holds the cases of the retired `security-issue-triage` suites `step-1-selector`, `step-5-confirm` and `step-7-recap`, and cases 1–2 of `step-6-body-scrub`;
it pins the `step-26-precedent-search` signal rule, which stays a model eval.
`tests/test_issue_invalidate.py` holds the cases of the retired `security-issue-invalidate` suites `step-2-import-path`, `step-5a-labels`, `step-5b-closing-comment`, `step-5d-email-draft`, `step-5e-rollup-entry`, `step-5f-confirm` and `step-7-recap`.
`tests/test_cve_allocate.py` holds the cases of the retired `security-cve-allocate` suites `step-1-blocker-checks`, `step-2-title-normalize`, `step-3-allocation-recipe`, `step-4-propose-updates`, `step-5-confirm` and `step-7-recap`.
`tests/test_issue_deduplicate.py` holds the cases of the retired `security-issue-deduplicate` suites `step-1-classify`, `step-2-extract-fields`, `step-3-merge-body`, `step-4-rollup-entries`, `step-5-confirm` and `step-6-recap`.
`tests/test_issue_sync_state.py` pins the `security-issue-sync` Step 1 observations;
`tests/test_issue_sync.py` and `tests/test_issue_sync_rules.py` hold the cases of its retired suites `step-bulk-selectors`, `step-bulk-orchestration`, `step-3-confirm`, `step-6-recap`, `step-guardrails`, `step-security-cc`, `step-draft-backend`, `step-ghsa-access-tier` and `step-5b-push-decision`.
`tests/test_issue_fix.py` holds the cases of the retired `security-issue-fix` suites `step-0-fix-flow`, `step-5a-branch-name`, `step-5c-title-check`, `step-5e-backport`, `step-5f-newsfragment`, `step-6-confirm` and `step-11-recap`, and pins the deterministic parts of steps 7, 8 and 9.
`tests/test_body.py` checks that the `tracker-body-template.md` files of the sibling import skills carry exactly the rendered headings.
