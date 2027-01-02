<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Security-issue lifecycle (end-to-end)
status: stable
kind: feature
mode: Triage
source: >
  MISSION.md § Rationale ("Security-issue handling is a load-bearing use
  case"). README.md § Skill families (security). The security skill
  family + tools/cve-tool-vulnogram + tools/gmail + tools/ponymail +
  tools/privacy-llm.
acceptance:
  - The flow runs import → triage → dedupe → CVE allocate → fix → sync →
    invalidate, each step a confirm-before-apply skill.
  - >-
    Tracker contents stay private; only stable identifiers (URLs, #NNN)
    are public-safe. Public PRs are scrubbed pre-disclosure.
  - Every applied state change is audit-logged.
  - Every drafted email answers exactly one inbound thread; replies to
    several threads are never combined into one message, in any skill or
    bulk mode (one thread split into several trackers gets one reply).
  - Every security skill runs for a maintainer who only installed Magpie,
    with no adopted project and no framework checkout.
---

# Security-issue lifecycle

## What it does

The framework's flagship, highest-procedure flow: handle an inbound ASF
security report end-to-end, from `security@` import through CVE
publication, with a human gate and an audit-log entry at every step.

## Where it lives

- Plugin: `plugins/magpie-security/`, the security family, with its docs in `docs/security/`; every skill under its `skills/`, and each skill's eval suite, maps here.
- Skills: `security-issue-import` (+ `-from-pr`, `-from-md`,
  `-from-scan`, `-via-forwarder`),
  `security-issue-triage`, `security-issue-deduplicate`,
  `security-cve-allocate`, `security-issue-fix`, `security-issue-sync`,
  `security-issue-invalidate`.
  `security-issue-import-from-scan` is the scanner on-ramp: it ingests
  multi-finding scan output through a pluggable scan-format adapter
  (`tools/scan-format/`), buckets each finding for operator review, and
  creates trackers only after per-finding confirmation.
  A scanner that mails the whole scan (the `anthropic-oss-scanner`
  format) is first materialised into a scan folder (#1786): the read-only
  `oauth-draft-fetch-message` saves the multi-MB message to a file, and
  `security-management issue-import-from-scan parse-email` splits it into
  `index.json` plus `evidence/<id>.md`, printing counts only, and refuses
  triage unless `checks.complete` holds (preamble totals, severity
  banners, `INDEX`, parsed blocks and signature agree).
  Attachments are saved byte-exact with their OpenPGP framing checked.
  The encrypted findings archive is always opened when the mail ships
  one: `open-archive` decrypts it in the sandbox with `gpg` under a
  throwaway `GNUPGHOME` (passphrase from a scratch file, on a pipe,
  `DECRYPTION_OKAY` required) and unpacks it with `tarfile`'s `data`
  filter after refusing links, special files, absolute and `..` paths
  and oversize or over-long archives; `parse-email --archive-dir` then
  links each finding's `REPORT.md`, patches and reproducer files and
  lists unlisted reports (previously sent, related) as `other_reports`,
  and triage reads those full reports, never the mail's one-line
  summaries. Nothing from the archive is run, built or applied, and
  `discard-archive` deletes the opened copy at the end of the run.
  A report built from such a private source stays a local file: no gist
  and no per-source post before disclosure.
  `security-issue-import-via-forwarder` is the relay sub-skill: handles
  reports relayed by an upstream broker (ASF security team or a
  third-party disclosure platform) by applying preamble-detect,
  credit-extract, and routing rules declared in
  `tools/forwarder-relay/`; never mutates tracker state on its own.
- **Local security triage queue pane (additive, Claude Code):** `plugins/magpie-security/hooks/security-triage-queue-pane.ts` provides a local-only `/magpie-security-queue` command (`$.fs.read` + `$.ui.open`) and interactive `Pane` UI with `[Sync]`, `[Allocate CVE]`, and `[Triage]` launcher buttons that stage commands to `.magpie-security-triage-action.json` under strict workspace confinement (Part 1; skill-side emission of `.magpie-security-triage-queue.json` is deferred to Part 2). On other harnesses or when the mod is absent, security triage skills continue normally. When writing the action file is refused or fails, the pane shows a warning instead of its "Staged" footer, so it never claims a command was staged (#2398).
- **Scan curation pane (additive, Claude Code):** `plugins/magpie-security/hooks/scan-curation-pane.ts`, registered from `security-panes.ts` (#2781), hydrates a `magpie-scan-curation` pane from the JSON findings list a Bash command matching `scan`, `asvs` or `import-from-scan` prints.
  The maintainer marks each finding import-as-tracker, pr-or-skip, skip or undecided, and can filter by bucket.
  On `Enter` the pane writes `scan-curation-decisions.json` to the working directory, best effort, and stages nothing else.
  Runtimes without mods triage the scan unchanged.
- **`issue-import-from-md` progress band (additive, Claude Code):** `plugins/magpie-security/hooks/import-md-progress-band.ts` (#2799) keeps in-memory batch progress and renders it above the prompt (`ui.render` on `AbovePrompt`) with no model turn.
  It updates from the skill's Writes to `import-md-<id>-proposal.json` and `import-md-<id>-recap.json`, and from Step 5d's `rollup-append` Bash calls.
  Before display it strips ANSI escapes, bidirectional overrides, zero-width characters and control characters.
  The skill still prints its own per-finding progress line.
- The agent rules for tracker work (other ASF projects' issues never named,
  Privacy-LLM routing, reporter-supplied scores informational only, CVE
  references never pointing at non-public threads) live in
  `docs/security/agent-rules.md`; the repository `AGENTS.md` keeps the
  external-content and confidentiality rules always loaded and points at
  that file before triage, import, sync, fix, proposing tracker field
  values, building a record or editing a security skill (#2433).
- Skill files live at `plugins/magpie-security/skills/<alias>/SKILL.md`
  (alias drops the `security-` prefix, e.g. `issue-import`), reached
  from `skills/security-<name>` symlinks.
  Oversized `SKILL.md` files were split (#1436): each keeps its
  orchestration (golden rules, Step 0, every step heading, gates, hard
  rules) and moves the elaboration verbatim into linked siblings one link
  away, such as `issue-import/apply.md`, `screening-and-proposal.md`,
  `duplicate-search.md`; `issue-fix/implementation-plan.md`,
  `tracker-update.md`; `issue-triage/classification.md`;
  `issue-sync/mail-preflight.md`, `next-step.md`;
  `cve-allocate/tracker-updates.md`, `title-normalize.md`, `reporter-draft.md`;
  `issue-deduplicate/merge-templates.md`; `issue-fix/outcomes/preflight.md`.
  `issue-import/attachments.md` is Step 4's attachment procedure: fetch
  through PonyMail `save_attachments`, decrypt an encrypted ZIP with the
  password the report itself gives (else ask the triager), read the files as
  data only, and record name, size and SHA-256 in the tracker description.
  The tracker body templates of `issue-import-from-md` and
  `issue-import-from-pr` live in a `tracker-body-template.md` sibling of
  each (#1499).
  Moved headings keep a one-line pointer in `SKILL.md` so anchors still
  resolve, and eval `step-config.json` files point at the sibling.
  The token-budget passes (#2459, #2465, #2466, #2470–#2472, #2480,
  #2482, #2484, #2506, #2518, #2520) went further, without changing what a
  run does: text a routine run never needs moves verbatim into a sibling
  read only on the path that needs it, behind a pointer that names the
  trigger, and text restating a linked tool or sibling is dropped.
  `security-issue-sync` reads `cve-regen-push.md` (Steps 5–5c) and
  `advisory-closeout-apply.md` from `apply-and-push.md`;
  `reporter-drafts.md`, `disclosure-escalation.md`,
  `milestone-create-close.md` and `advisory-url-capture.md` from the
  Step 2b lookup; and `multi-pr-fetch.md` (several fix PRs) and
  `credit-policies.md` (an extracted credit) from Step 1.
  `security-issue-import` reads `forwarder-prescreen.md` only when
  `forwarders.enabled` is set, `apply-batched.md` only for a batched
  apply, `apply-non-import.md` for non-import and rejection dispositions,
  and `negative-drafts.md` before proposing a negative-response draft.
  `security-issue-import-from-scan` reads `email-scan.md`,
  `vetted-reads.md` and `batched-apply.md` only when a scanner email, a
  vetted read or a batched apply is in play.
  Its open-work check (`open-work.md`) runs for every finding: open trackers with their fix PRs, open upstream issues, and open upstream PRs, whose diff decides whether they count.
  The same pattern gives `cve-allocate` `handoff.md`, `relay.md` and
  `no-secure-setup.md`; `issue-fix` `prerequisites.md` and
  `pr-open-fallback.md` (its Step 9 publication backstop now sits in
  `implementation-plan.md` §5c, which Step 5 always reads);
  `issue-triage` `inputs.md` and `non-github-queue.md`;
  `issue-deduplicate` `without-secure-setup.md` and `batch-apply.md`; `issue-import-from-md`
  `credited-handle.md`; `issue-import-from-pr` `duplicate-hit.md`,
  `scope-outcomes.md` and `reporter-credit-rationale.md`; and
  `issue-import-via-forwarder` `standalone.md`, `bot-credit.md`,
  `credit-null.md` and `collaborator-warning.md`.
  Every lifecycle skill has a `pointer-routing` eval suite whose cases
  check that a run reads the sibling it needs (sync adds `-skill`,
  `-gather` and `-apply` suites, import `-propose` and `-apply`).
- `tools/security-management` (stdlib, runs nothing) holds the
  deterministic rules of the security skills, one CLI family per skill
  over a shared library (`body`, `rollup`, `refs`, `titles`, `grammar`,
  `keyword`, `fields` / `threads` / `dispositions` / `selectors` for
  reading existing trackers, and `drafting` / `recipients` / `numbered`
  for reporter drafts, the security CC and the numbered-proposal reply,
  #1672). It reuses, never copies, three stdlib workspace members:
  github-body-field (the field parser), generate-cve-json (the bot-credit
  policy) and magpie-vcs (the embargo scrub of public text). Every skill
  of the family — the five importers, triage, invalidate, cve-allocate,
  deduplicate, sync and fix — now has its family. For `security-issue-import` it decides the Step 0
  disclosure-governance defaults, the Step 1 pre-filter, the Step 2
  `threadId` batches and their attribution, the Step 3 forwarder
  pre-screen, the Step 6 reply grammar and the Step 7 receipt-draft
  matrix, and renders the tracker body (the report as defanged markdown
  under a fixed `> [!NOTE]` data marker, or an inert fenced block with
  `description_format: inert`, `_No response_` for empty fields, headings from
  `tracker.body_fields`), the rollup entry,
  the rejections-ledger record, the fix-already-public reply and the
  Step 8 recap. Classification, field extraction, PII identification,
  fuzzy duplicates and canned-response choice stay with the model;
  report text reaches the tool only in files the Write tool created.
  For `security-issue-import-from-pr` it parses the PR reference
  (refusing other repositories), detects the scope from the changed
  files (tests stripped, mixed-scope stop, sub-packages of one scope),
  checks the milestone by exact match, builds the duplicate query (warning
  at 30 hits), and renders the title, body (sentinels, bot author left
  `_No response_`), labels, rollup entry and recap; the milestone
  choice, title paraphrase and *Affected versions* stay with the model.
  For `security-issue-import` its `title` command strips the mail prefixes
  and returns the title's `length`; over 100 characters the skill proposes
  a shorter title instead.
  For `security-issue-import-from-md` it parses the findings file
  (`not-a-findings-file` on another shape, `UNKNOWN` severity and
  `<upstream>` fallback with warnings), cleans the search keyword, and
  renders the body (each section defanged markdown, or an inert block
  with `description_format: inert`, the Recommended-fix
  `<details>`), rollup entry, proposal table and recap; duplicate
  judgement and the credit decision stay with the model.
  For `security-issue-import-via-forwarder` it runs the Step 0 checks,
  detects the adapter (first enabled match wins, collaborator warning),
  classifies a credit's kind under the bot/AI policy and routes the draft
  (first contact handle, question mode, negative-space suppression in
  sync); credit-line extraction and naming the milestone stay with the
  model, and it never redacts again.
  For `security-issue-import-from-scan` it enforces that only the
  import-as-tracker bucket creates a tracker, renders the per-scan and
  cross-scan triage report, parses the operator's decision and lists the
  scrub hits of a public report without rewriting it; bucketing and its
  grounding stay with the model. An otherwise import-as-tracker finding
  whose release check is `never-released` goes to defense-in-depth.
  For `security-issue-triage` it resolves the selector into its `gh`
  query (CVE token, undeclared scope label and bare `--retriage` are
  hard errors), applies the Step 1 stop cases (empty, the 1000 cap, a
  CVE on several trackers, `--retriage` over 50) and the 20-issue
  GraphQL batches, decides the four-rule pre-flight skip (the mail
  rule in a second pass, the thread field read through
  github-body-field), turns rated precedents into the Step 2.6 signal,
  picks at most 3 roster handles by the routing priorities, decides the
  release check (`released`: from the upstream release tags matching
  `release_tag_pattern`, default `^v?\d+(\.\d+){1,2}$`, and the per-tag
  path and commit evidence the agent read in the local clone,
  `never-released` only when every final release was checked and holds
  neither, `released` when any holds either, otherwise `unknown`, so no
  final release at all is `unknown`), renders
  the proposal (its two markers, the DEFENSE-IN-DEPTH sentence, the
  FIX-ALREADY-PUBLIC reply draft; a CVSS severity, an off-roster handle
  or an unknown canned heading refused), replaces bare names, parses the
  Step 5 reply (nothing posts by default; edits and re-classifications
  are re-drafted before posting) and renders the recap; classification,
  choosing the Security Model passage, precedent rating, routing candidates and
  injection flagging stay with the model.
  For `security-issue-invalidate` it parses the selector (single, list,
  `proposed` with its 1000 cap and batched read), checks team consensus
  (only a roster member's INVALID proposal, acknowledged by another
  roster member), decides the Step 0 hard stops from labels, the *CVE
  tool link* field and the generic CVE state, reads the import path and
  reply thread from the mailing-thread field (relay threads excluded),
  plans the reporter draft (skip, surface an existing draft, block
  without `security_cc` or with the private list as a To/Cc recipient, or
  recipients (the private list in Bcc only, when the project has no dedicated
  security list), `Re:` subject, thread anchor and backend), greps the
  composed reply for tracker references, the CVE-tool URL, CVSS, other ASF
  projects and the private list in To/Cc, and renders the labels, board
  queries, closing comment, rollup entry (exactly one Reporter-notification
  line or a refusal naming the missing field: a GHSA case without
  `ghsa_id`, a relay without `forwarder_contact`, or a quote missing a key;
  a GHSA closing comment not yet posted renders its URL and state as
  `<pending>` with `needs_amend`, amended in 6f, never a
  `GHSA-XXXX-XXXX-XXXX` or `<URL>` placeholder, #2851, #2855),
  confirmation forms, apply order and recap; mining
  the reasoning, choosing the canned section and writing the reply stay
  with the model.
  For `security-cve-allocate` it reads the tracker and an optional CVE
  override (a malformed CVE token refused, never repaired), decides the
  Step 1 blockers (closed, a CVE in the field or the `cve allocated`
  label unless it is the override already wired in, `duplicate`, not
  exactly one scope label, an undecided field; `needs triage` warns only
  when nothing blocks, and so does the release check: a `never-released`
  verdict passed as `released` is a warning that needs the user's explicit
  confirmation that a CVE is still wanted, `unknown` a soft warning that
  the check was not done, and it never blocks), strips the title by the project's names and
  tracker prefixes (an over-strip warning under 3 words, and a length
  warning over the title's budget: 100 characters, less when the CVE tool's
  product prefix leaves less of the record's 256), maps the API
  pre-flight and allocation exits to the next step (never re-running an
  allocation on its own), renders the API proposal, the self-service
  recipe or a non-member's terse relay, takes the CVE ID from the
  paste-back (in a batch, one `<N>: CVE-…` line per tracker, #2823), plans the reporter status draft (both routing modes, the
  primary thread, an existing draft surfaced; on a tracker that merged
  several independent reporters, one plan and one draft per reporter, each
  on its own thread, a relay line being no further reporter), greps it for the CVE-tool
  URL and the CVE ID, and renders the numbered proposal, the rollup entry
  (a pending draft claimed only after checking Drafts), the confirmation
  forms, the per-backend apply order and the recap; writing the draft
  stays with the model, and the allocation itself with the user. The
  reporter draft names the bare CVE ID, never the CVE-tool URL.
  `shared.drafting` holds the backend choice and leak scan both skills use.
  For `security-issue-deduplicate` it reads the kept and dropped trackers
  (one tracker is refused: the kept side is the user's call), checks both
  are open with the same single scope label and neither `duplicate`,
  applies the CVE rules (a CVE only on the dropped side means swap, a
  `public` record refuses, the kept CVE must be at least as far along and
  the dropped one's ID is kept for the next issue or retracted, unless both
  trackers carry the same CVE),
  reads both bodies' fields (the CVE JSON
  attachment cut off), and rewrites the kept body field by field through
  github-body-field's `replace_field`, so the attachment and extra fields
  stay byte-exact: the dropped report verbatim in a collapsed *Second
  independent report* block (reporter CVSS removed, field-ending and
  machine-marker lines escaped, an unmatched `</details>` defused), both
  credits, threads and fix PRs, the kept severity, and a CWE conflict as a
  blocker; it renders both rollup entries, the numbered proposal, the
  per-backend apply order (refused while a blocker is open) and the
  recap. The root-cause judgement, the headline and analysis, and any
  merged summary or widened versions stay with the model.
  `shared.numbered` is the numbered-proposal reply grammar both skills use.
  For `security-issue-import`, `shared.grammar` reads the Step 6 reply:
  one go word accepts the default (import) for every importable candidate,
  and an empty reply, or one of symbols only (`?`, an emoji), is `ambiguous`, so nothing is created or drafted until the user answers (#3283).
  For `security-issue-fix` it maps `magpie-vcs fix-flow` onto the flow,
  checks every public surface (branch, title, body, commit message,
  newsfragment, comments) against the 5c forbidden terms through
  `magpie_vcs.publication.scrub` (plus reporter names, verbatim private
  text and `security` in a branch name), picks the backport labels, parses
  the plan confirmation, decides when the adversarial reviewers run, and
  drives the Subversion private-patch and publication gate (a `commit` or
  `new-branch` without `--scrub` is never shown) and the recap; the
  fixability call, the plan, the code and the PR body stay with the
  model.
  For `security-issue-sync` it parses the selector into its `gh` reads (a
  malformed `CVE-…` token stops it before any search), resolves their
  results (the rejections ledger dropped, the closed `announced` bucket
  cut to 90 days, a CVE matched only in the *CVE tool link* field, capped
  lists flagged), writes the batched pre-flight read and applies the
  no-op rule table (never skipping an explicitly named tracker), sorts
  the subagent reports into the CVE-affecting and non-CVE-affecting
  buckets (the `allocated → review-ready` push riding the latter), collapses
  many team nudges into one state-summary email to the private list, parses
  the single and bulk confirmation forms, checks the proposal's surfaces
  against the Guardrails (reporter CVSS, other ASF projects, link forms)
  and renders the recap. It also resolves the security CC through the
  configuration layers (an explicit null disables the fallback) and the
  drafting backend, routes each GHSA advisory change by access tier (an
  admin-only change at the collaborator tier, or after a `403`, is a draft
  relay, never a tracker comment; a reporter reply is a confirmed post
  through the advisory comments API when it answers, a browser paste when
  it does not), sorts the advisory discussion since the `ghsa-discussion`
  rollup marker by author role (team only from the tracker collaborator
  roster), computes the advisory field mirror (the minimal `PATCH`, never
  `state` or collaborators, plus advisory values proposed for empty tracker
  fields, never severity) and its backfill plans, and the two-way comment
  sync (every advisory comment copied into the tracker; only comments the
  team marks for the reporter proposed for the advisory), and walks the
  Step 5b push flow,
  checking the title, title-length, upgrade-target and CWE gates itself and
  taking the four judged gates as the model's verdicts; the title-length
  gate reads the record generator's `--report-json` and the JSON's own
  title, blocks over 256 characters (bare or posted with the product
  prefix), and returns a title over 100 in `warnings` on every answer; the
  upgrade-target gate accepts the `NEXT VERSION` placeholder, with a warning,
  only on an `allocated` record whose fix is unreleased. A state fetch that fails after
  the push is a recap blocker that posts nothing about the hand-off that run.
  The stage-specific Step 2b bullets live in `release-manager-comments.md`
  and `post-advisory-records.md`, read when `signals-to-actions.md` says so.
  When `release_plans.backend` is `github-wiki` or `upstream-issue`, the release-manager lookup
  of Step 2c reads the release-plan store (`vetted-op-read release-plan-get`, or
  `release-plan-issue-get` for the public planning issue, its plan name the release's
  upstream milestone title) as its second source, after `release-trains.md` and before the project
  wiki and the `[RESULT][VOTE]` thread, and the same lookup gives a provider
  wave milestone its cut date and release manager (`release-plan-lookup.md`);
  unset, the lookup is unchanged. A refusal "no release plan" falls through to the
  next source, any other refusal is surfaced in the recap, and a value the
  plan lacks is never guessed. When the sync sets a milestone for a release
  that has a plan, `issue-sync release-plan-add` builds the plan block with
  the tracker added (sorted, deduplicated, or `changed: false` when it is
  listed) and the run proposes it as one numbered "add the tracker to the
  plan" item; the write is a `release-plan-put` only after the user confirms
  that item, and it first re-reads the plan (`release-plan-get`) and re-runs
  `release-plan-add` on the fresh fields, writing only the fresh block with the
  read's `block_hash` as a compare-and-swap and in update-only mode. A compare-and-swap
  refusal re-enters that read-and-build step rather than overwriting a concurrent edit. When
  the fresh read says the tracker is listed (`changed: false`) or finds no
  plan, or the helper refuses, nothing is written and the recap says why;
  several confirmed plan items are applied one at a time, each after its own
  fresh read. With no plan the run writes nothing and leaves one recap note
  pointing at `prepare plan`, which alone creates plans; the sync never
  creates a plan. The tracker hand-off is for the private wiki only: with
  `upstream-issue` the sync proposes nothing for the plan, and never writes
  anything from the tracker to the public issue, its comments or its milestone.
  The conditional Step 1 sub-steps live in `cve-record-comments.md` (1e),
  `closed-tracker-check.md` (1g) and `release-vote-detection.md` (1h), read
  when `gather.md` says so.
  Step 1a reads the tracker body through `issue-sync issue-body` on the
  vetted `issue-view --save` copy (#2496): it returns the body without the
  embedded CVE JSON block, every other byte kept, using the generator's own
  span logic, because only the regeneration step reads that block (from the
  saved issue); malformed markers keep the body whole and return a `note`
  that blocks the regeneration step.
  The Step 1 observations
  that are arithmetic are code too: the disclosure-window flags, reporter
  staleness, the closed-`announced` cve.org move with the security-pages
  markers and the advisory-records step, and the release-vote match; mining signals, gathering
  state, judging those gates and writing comments and drafts stay with
  the model.
- Shared recipes instead of per-skill copies (#1437): the safe-create
  recipe for a tracker with an attacker-controlled title is
  `tools/github/operations.md` § *Create* (Write-tool title file,
  `gh api -F title=@<file>`), though the importers now use
  `issue-create-labeled` instead (#1982), and the import skills and
  `security-issue-invalidate` point at `tools/github/project-board.md`
  for the orphan-issue, introspection and archive board recipes.
- The tracker's Projects V2 board stays security-only: `security-issue-sync`
  adds, moves and archives items through the vetted `board-*` operations and
  its end-of-sync sweep archives non-security items (#2179, #2181; see
  [vetted-command-surface.md](vetted-command-surface.md)).
- Status rollups are written by `tools/github-rollup/`
  (`append`, `amend-latest`, `fold`, `list`, `latest`).
  Under the secure setup that CLI's `gh` runs sandboxed and fails, so the
  same rollup and body-field procedures are reachable through the
  sandbox-exempt `vetted-op-tracker` entry point (`rollup-append`,
  `rollup-amend-latest`, `rollup-fold`, `body-field-set`) and
  `vetted-op-read … body-field-get` (#1448; see
  [`vetted-command-surface.md`](vetted-command-surface.md)).
  Since #1451 the security skills call those procedures for every rollup
  and single-field write (import, import-from-md, import-from-pr,
  invalidate, deduplicate, cve-allocate, issue-fix, sync), so the rollup
  and the issue body never enter the agent's context.
  Entry templates keep their body text; the tool writes the `<details>`
  envelope and the marker line.
  `rollup-amend-latest` fills invalidate's draft id into the entry it
  just wrote, `rollup-fold` replaces the hand-rolled fold-legacy
  sequences and deletes the legacy comment only after the append
  succeeded, and `body-field-get` / `body-field-set` replace whole-body
  rewrites that touched one field; sync keeps a whole-body write only
  where it adds sections the body lacks.
  The CVE JSON block is regenerated without `gh` in the sandbox too
  (sync's Step 5, cve-allocate's item 4, deduplicate's item 6): vetted
  `issue-view` and `collaborators` reads saved to the workspace,
  `generate-cve-json --issue-json … --collaborators … --attach
  --output-body …` on them, and the vetted `issue-edit-body` write.
  Each skill notes once how to run the same operations without the
  secure setup, through the `github-rollup` and `github-body-field` CLIs.
- When the approved vetted-ops policy turns batching on
  (`[approval] private_tracker_writes = "batch"` or `"none"`), the bulk
  tracker writes of `security-issue-sync` bulk apply,
  `security-issue-import` Step 7 and `security-issue-import-from-scan`
  Step F go through one checked manifest per phase
  (`vetted-op-read batch-check`, then `vetted-op-tracker-batch`, or
  `vetted-op-tracker-batch-unprompted` under `none`), one
  confirmation per batch; an import runs two batches (the creates, then
  board moves and rollup entries on the new numbers). A bulk sync runs a
  second manifest after the regeneration: the body rewrites, CVE-tool record
  pushes (never to `PUBLIC`) and confirmed advisory replies, on the prompted
  entry point only. Gmail drafts and public comments stay one confirmation
  each, and the batch entry point refuses them by name.
  `security-issue-triage` Step 6 posts two or more confirmed proposals as one manifest from `<sm> post-plan` (`batch-post.md`), and `security-issue-import` posts its rejections-ledger records and cross-thread comments as one manifest from `<sm> comment-plan`; with one item, or under `each`, both return the single calls (#2825, #2826).
  `security-issue-invalidate` bulk mode runs two manifests from `<sm> batch-plan` when two or more trackers are confirmed: every rollup entry first, then each tracker's closing comment, labels, close and board archive; the reporter drafts are created before them, one by one (#3073).
  `post-plan` takes only positive issue numbers; `comment-plan` also takes Jira and local-files tracker IDs and refuses a body file outside the workspace, a `..` path or a file listed twice; a batch is capped at 200 entries, and a stopped batch is read back before resuming with its resume command, so nothing posts twice.
  `security-issue-deduplicate` Step 5 applies one or several confirmed merges as one manifest from `<sm> batch-plan` (`batch-apply.md`): each kept tracker's body first, each duplicate's close last, a kept CVE ID's writes before that close, and the CVE JSON and any retraction after the batch.
  GitHub advisory receipts and fold-ins stay single calls.
  A batch that stops mid-way keeps its manifest as
  `<name>.stopped-at-<N>.json` and resumes with `--start-at` under the same
  `--expect` digest, so no entry runs twice (#2676). With the default `each`
  the skills write one call at a time, as before (see
  [vetted-command-surface.md](vetted-command-surface.md)).
- Tools: `tools/cve-tool-vulnogram/generate-cve-json` (CVE 5.x JSON),
  `tools/cve-org`, `tools/gmail` + `tools/ponymail` (mail), and the
  `tools/privacy-llm` gate/redactor ([the privacy gate](privacy-llm-gate.md)).
  The `gmail-plaintext` MCP server (`oauth_draft.mcp_server`) runs outside
  the sandbox, so a caller-supplied `credentials_path` must be a `.json`
  file directly in `~/.config/apache-magpie/` or in the directory of
  `$GMAIL_OAUTH_CREDENTIALS`, reached through no symlink (#1795).
  `setup` Step 9d registers it from the installed plugin
  (`uvx --from "$HOME/.claude/magpie/security-tools/gmail/oauth-draft[mcp]" oauth-draft-mcp`),
  never from the materialised copy under `~/.cache/apache-magpie/framework/`,
  with `UV_CACHE_DIR=$HOME/.local/share/apache-magpie/oauth-draft/uv-cache` in the registration (`--env`) so the server's packages sit in a directory sandboxed commands cannot write (#3709),
  and `isolated-setup-update` reports a registration that still names that copy.
- `tools/asf-security-dash` (`magpie-asf-security-dash`, `**Organization:**
  ASF`) — the read-only bridge to `dash.security.apache.org` behind
  `security-issue-sync`'s dashboard mode (#1780; see
  [adapters.md](adapters.md)).
- The `magpie-security-tools` substrate plugin (#1787) ships copies of the
  tools the security skills run (`security-management`, `github-body-field`,
  `github-rollup`, `generate-cve-json`, the Vulnogram `oauth-api`,
  `privacy-llm/checker`, `vcs`, `local-tracker`, `jira`, `gmail/oauth-draft`,
  `asf-security-dash`, `security-tracker-stats-dashboard`, and the
  forwarder-relay registry with `gmail/asf-relay.md`),
  kept identical to `tools/` by `tools/dev/check-family-plugins.py`.
  Its SessionStart hook (`security-management/hooks/link-framework-path.sh`)
  copies them once per plugin version to
  `~/.cache/apache-magpie/framework/<version>` and advances `current` on upgrade,
  so `<framework>` on a marketplace install is
  `~/.cache/apache-magpie/framework/current` and every
  `uv run --project <framework>/tools/<tool>` works unchanged.
  `security-management` runs with
  `uvx --from <framework>/tools/security-management`, which keeps its
  environment in the uv cache and writes nothing into the project, so it also
  runs when `<framework>` names a read-only copy such as the plugin install
  under `~/.claude/magpie/security-tools`.
  Sessions that start together share those links: a "File exists" from a
  concurrent `ln -sfn` counts as success when the link already names the
  wanted target, and the hook retries a few times before failing (#2494).
  Setup installs it with `magpie-security`; pre-flight and upgrade name it
  when missing.

## Behaviour & contract

- **Confirm-before-apply at every step.** Imports create trackers only
  after confirmation; triage posts proposal comments and never decides
  (except an opt-in fast-track the operator confirms per tracker, below);
  allocation is PMC-gated; fixes draft PRs the human opens.
- **Confidentiality (three layers, see `AGENTS.md`):** tracker URLs and
  `#NNN` are public-safe identifiers; tracker *contents* are private;
  the security framing of a public PR is embargoed until the advisory
  ships.
- **Report attachments are fetched, never run (#1828).**
  `issue-import/attachments.md` saves each message's attachments into its
  own `<PONYMAIL_ATTACHMENT_DIRS root>/<threadId>/<mid>` directory, which
  the agent only reads.
  A wrong or missing password is the triager's to supply, never guessed or
  retried in variants, and the password is never copied beyond the verbatim
  body; 7z, RAR and PGP files are saved but not decrypted.
  Nothing from an attachment is executed, built or unpacked further, text
  addressing the agent is flagged as injection, and copied content goes
  through the same redaction as the body.
  Without the tool, or for a Gmail-only report, the proposal lists the names
  as not fetched; `get_source`, `get_mbox` and downloads are never used to
  recover one.
- **Report text is defanged in the tracker (#1672, #2048).** The
  importers put reporter-derived long text (the mail body, the PR
  description, each findings-file section) into the body in the project's
  `tracker.description_format` (`shared/body.py` `report_block`). The
  default `markdown` keeps the reporter's formatting readable and
  neutralises only what could change the tracker or leak: `#`–`###`
  headings (also behind `>` / list markers) are demoted to `####` and
  setext underlines escaped, so no line ends or opens a field; every HTML
  opener and image is defused (no tag, comment, `<details>` or tracking
  pixel renders); `$` math, GitHub alert markers and link reference
  definitions are escaped to visible text, and math / diagram fences open
  as `text`; glyphless characters (format, bidi, variation selectors,
  fillers) show as `[U+XXXX]`; bare `#NNN`, `GH-NNN` and `@`-mentions are
  wrapped as inline code, or broken with a word joiner where code-span
  boundaries are uncertain; only column-0 fenced code stays byte-exact
  (a `###` / `<!--` line in it gains a leading `\`), an indented or
  nested fence is broken and escaped as prose, a mail client's indented
  code block becomes a column-0 fence with a guessed language, and an
  unclosed fence is closed before the next field. Every changed line is
  listed in `escaped_lines`. `security-issue-import` puts the report
  under a fixed `> [!NOTE]` marking it as the reporter's data
  (`DATA_NOTE`). `description_format: inert` restores one fenced block
  with info string `text`, its fence one backtick longer than the longest
  backtick run, byte-exact except the same field-ending and `<!--`
  escapes, so nothing in it renders. Short fields stay one-line escaped
  values. The rendered body must pass github-body-field's normaliser
  (exactly the template fields once each, nothing to decide) or the
  render is refused.
- **Field reads and writes fail closed (#1672).** github-body-field is the
  one implementation of the body-field contract, for reading and writing;
  generate-cve-json and vetted-ops (a byte-identical copy) read through
  it. Every `###` line at column 0 (then a space, a tab or nothing) ends a
  field, code block or not, so no fence or macro can merge two fields;
  closed code blocks (CommonMark fence pairs, Jira `{code}` /
  `{noformat}` blocks) only choose which `### <name>` is the field — the
  one outside every closed block; a field quoted only inside closed blocks
  is absent — and a block left open marks nothing. A Jira macro opened
  mid-line before field headings is a `macro-ambiguous` decision. Two copies outside closed blocks with different
  values are a `duplicate` decision; a heading-shaped line that ends no
  field but names a known field is a `container-heading` decision, never
  taken and never ignored. `extract_field` / `body-field-get` refuse an
  ambiguous field and `replace_field` / `body-field-set` refuse a value
  holding a line that would end the field, a span holding a
  heading-shaped line, and a rewrite that would change another field. The
  local-files tracker and the Jira bridge read and write fields through
  byte-identical copies of the parser (the Jira bridge after reading wiki
  `h1.`–`h3.` headings outside closed blocks as `### <Heading>`), matching
  names case-insensitively; a test runs every implementation over the same
  bodies and requires the same reads and writes. The rules are stated once,
  language-neutral, in `tools/body-field-contract/contract.md`
  (`contract:body-field`, RFC 2119 clauses `BF-*`, with the writer
  escapes for untrusted text), and its JSON Lines conformance cases, each
  naming its clause, run against every implementation in the tree.
- **CVE fields come from the team or a confirmed proposal (#1672).** When
  `generate-cve-json --report-json` lists missing or ambiguous fields,
  sync, cve-allocate and deduplicate follow
  `issue-sync/outcomes/cve-json-fallback.md`: the session's own model
  proposes values (never *Severity*, never the CVE link), the user
  confirms each, and the rollup records them as AI-proposed; a duplicate
  is resolved by the user's choice through `body-field normalise --keep`
  and a confirmed whole-body rewrite.
- **Reporter PII redacted in-context; reporter *credit* preserved** in
  the CVE `credits[]` only after the reporter confirms on the thread.
- **Audit log** of every applied change (redacted identifiers only).
  The per-tracker status rollup is recognised by a first line carrying the
  canonical `<!-- apache-magpie: status-rollup v<N> -->` marker or the
  legacy `<!-- <name> status rollup v<N>` one (#1444), the canonical one
  winning when a tracker carries both, and a new rollup always gets the
  canonical marker, so the rollup works on any adopter's tracker and is
  never duplicated under a second marker (#1665).
  `amend-latest` fills in a value on the newest entry (refusing when that
  entry has a different action), and `fold` moves a legacy bot comment
  into the rollup, deleting the original only after the append succeeds.
- **One forbidden-term list for public PRs.** `security-issue-fix` 5c is
  the single list that 5g, Step 7, Step 9 and the guardrails check
  against: CVE IDs, `CVE`, `vulnerability`, `security fix`, `advisory`,
  `security@`, vulnerability-class names (for example `SSRF`,
  `path traversal`), reporter names, and exploitation detail.
  Naming the affected component and the behaviour change neutrally is
  allowed.
  A `<tracker>` link is also allowed in the public PR body, as a bare
  identifier with no security framing around it; the skill's description
  and golden rules no longer forbid linking back to the tracker (#1447).
  The agent-guard `public-surface` guard (below) replaces the narrower
  `security-language` guard and is a backstop, not a replacement for this
  check: it covers public `git commit` / `tag` / `merge` messages and `gh`
  writes, including `gh api` pull-request writes, and fails closed on text
  it cannot read. It does not see branch names or newsfragments, and text
  it passes can still describe the vulnerability in other words (#1444).
- **Subversion projects fix through a private patch, then a gated
  commit.** `security-issue-fix` picks its flow with
  `magpie-vcs fix-flow --declared <Tools enabled → Source control>`:
  Git keeps the PR flow; `svn` (`asf-svn`) takes the
  `patch-then-commit` flow in `issue-fix/subversion-flow.md`, because
  there `commit` and `new-branch` are the publication.
  The patch is attached to the tracker (or posted as a private comment
  on a GitHub tracker) and drafted to `<security-list>`; only after the
  user confirms the team cleared it does `magpie-vcs propose-commit`
  scrub the message, the diff, new files and the branch name, refuse
  paths outside the agreed file list, and print the commands, and
  `commit --scrub` / `new-branch --scrub` repeat the scrub before the
  VCS runs (exit `3` on a hit).
- **A deterministic public-surface scrub backs the skill's own check
  (#1676).** In every harness agent-guard covers, with the `magpie-security`
  plugin installed, the agent-guard guard
  `plugins/magpie-security/skills/issue-fix/guards/public_surface.py`
  intercepts `git commit` / `tag` / `merge`, `gh pr`, `gh issue`,
  `gh release create`, `gh api` and every other `gh` write, reads the
  message or body they carry (`-m`, `-F`, `--body-file`, `@file`) and the
  files `gh gist` and `gh release` upload, fails
  closed on text it cannot read ahead (stdin, a heredoc, a variable, a
  wrapper), and blocks the call on a forbidden term, at zero token cost
  when the text is clean. It replaces the earlier Claude Code mod and the
  narrower `security-language` guard; the shared corpus
  `tools/agent-guard/tests/public-surface-corpus.json` holds the decisions
  it must reach.
  It keeps no list of its own: agent-guard's `forbidden_terms.py` is
  generated from `magpie_vcs.publication.DEFAULT_TERMS` by
  `tools/dev/sync-forbidden-terms.py`, which a pre-commit hook checks.
  A command aimed at `tracker_repo`, or at a private repository the tracker
  lists in `private_repos` (its manifest naming `upstream_repo`), by an
  explicit `--repo` or a pull request or issue URL is exempt;
  one aimed at `upstream_repo` or run in an upstream working tree is
  scanned, and unrelated repositories pass unchecked.
  Both the exemption and the pass rest only on what the agent cannot write:
  the tracker named by the manifest committed at `HEAD`, confirmed by its own
  `.apache-magpie-overrides/project.md` on GitHub naming itself
  `tracker_repo` and by GitHub reporting it private, with `upstream_repo`
  from that GitHub manifest; local manifests and `user.md` only add
  upstreams (a URL, `user@host:`, `github.com/` or `.git` spelling of
  exactly `owner/name` on github.com counts as its plain `owner/name`;
  only the value's first word is read, and one that names no
  repository, such as `TBD`, `see: owner/name` or an absolute local
  path, adds no upstream;
  a relative or `~` path counts by its last segment;
  a host without a dot followed by a single segment, such as
  `https://gitserver/name` or `git@gitserver:name`, adds no upstream,
  since it would read as a plain `owner/name`;
  any other value, on another host (`git@ghe.example.com:name`
  included) or not exactly `owner/name`, counts only by its last
  segment as a name, never looked up),
  and a failed or timed-out lookup means the command is scanned.
  A target counts only as a plain `owner/name` (a host, URL, `.git` or
  `.wiki` spelling, or an owner with a dot, is scanned), and passes as unrelated only when every
  name GitHub gives it (after a rename or transfer redirect, and its
  parent's and source's) is neither an upstream nor a fork of one,
  under every name GitHub gives each upstream; a failed lookup for an
  upstream, more than four distinct remote repositories, or more than four
  upstreams means the command is scanned.
  A `git commit` / `tag` / `merge` with no target passes on the
  checkout's remotes as `git remote -v` resolves them, on the same terms;
  a `gh` command with no target never passes on remotes, and neither does
  a command whose harness named no directory (the line then starts where
  the session started). The `git` lookups carry agent-guard's `-c` pins,
  `protocol.ext.allow=never`, `protocol.file.allow=never`,
  `--no-lazy-fetch` and `GIT_NO_LAZY_FETCH=1`, and every lookup of one
  command shares one wall-clock budget.
  A file the command names is read only when it is a regular file of at
  most 1 MiB; the command's own input under any name (`-`, `/dev/stdin`,
  `/dev/fd/N`, `/proc/<pid>/fd/N`) is dynamic input, unless it is a `-`
  the command reads as its input and `<` redirections name the files it
  comes from, which are then read: every one of them, since bash reads the
  last and zsh each in turn, and a heredoc, a here-string or `<&` among them
  is dynamic input; a FIFO, a device or a larger file is
  unreadable, so the command is blocked.
  Where `gh` opens a file named `-` (a release asset, `gh gist edit -a -`),
  that file is read instead.
  Flags are read as `gh` reads them, a cluster of short flags (`-pd`)
  and the value of a flag the guard does not read included, after the
  shell's redirections are taken out: the words the shell reads as one,
  written with an unquoted operator, which are scanned all the same.
  An unquoted `<` or `>` ends the word written before it unless that word
  is the operator's descriptor, so
  `-R org/proj<notes.md` is an argument followed by a redirection, and so
  does an `&` that starts `&>` or `&>>` (`notes.md&>/dev/null`).
  Where bash and zsh split a line differently, the guard reads the words
  of both: the descriptor rule is bash's, and a descriptor zsh or bash 3.2
  reads as an argument (`10<`, one a line continuation joins to its
  operator, `{fd}<`) is refused, or dynamic input behind a wrapper; a `-`
  after `>&` or `<&` is the
  close bash reads, and a new word starts after it; zsh's numeric glob
  (`<->`, `<1-9>`) ends the word before it, as bash reads it, and is
  dynamic input.
  A quoted word that only looks like a redirection (`"<!-- x -->"`) is an
  argument like any other.
  On a command provably aimed at the framework repository itself,
  `apache/magpie` (an explicit `--repo`, or a trusted checkout whose remote
  is the upstream; never the text), the exact names in
  `publication.FRAMEWORK_IDENTIFIERS` (security-family skills, tools,
  vetted operations and files such as `generate-cve-json` or
  `github-advisory.md`) are cut out before the scan (#2134, #2143), and,
  when the command's target is also trusted (a simple `gh` command that
  no environment variable or earlier segment can steer elsewhere), the
  bare word `CVE` / `CVEs` (`publication.FRAMEWORK_ALLOWED_TERMS`) is
  not reported (#2828); a CVE id and security-fix framing are still
  matched on the text as written, every other term still blocks, and on
  every other repository the names and the bare word block as before.
  `MAGPIE_ALLOW_EMBARGO_TERMS=1` (exactly `1`), set in the environment the
  agent starts with, is the maintainer's escape hatch after disclosure; on
  the command line it does nothing, and any other value leaves the scrub on.
  It fails closed (#2071): an error while evaluating a command blocks it
  unless that escape hatch is set.
  When a blocked `gh api` write has a vetted route, the reason names the
  exact operation (#2057): a POST to an advisory's comments endpoint maps to
  `advisory-comment`, a PATCH to `issues/comments/<id>` to `comment-update`
  and a POST to `issues/<N>/comments` to `issue-comment`.
  A `gh api` edit of an issue is looked up on GitHub, to tell an issue from a
  pull request, only when its endpoint is a plain
  `repos/<owner>/<repo>/issues/<N>` path; any other spelling is checked as a
  pull request edit (#3503).
  The reason adds that the calling skill needs the operation in its
  `[callers]` list in the adopter's vetted-ops config, which is a
  maintainer's change.
  Advisory record field edits and advisory comment edits have no vetted
  operation, and the reason points at the advisory web UI.
  The block decision itself is unchanged.
- **Adversarial review before a PR, on public content only.**
  `security-issue-fix`, `security-issue-import-from-pr` (over the patch it
  verifies) and `security-issue-import-from-scan` carry the shared
  pre-PR adversarial-review block (#1372).
  Unlike other families, the security family runs it whenever at least
  one reviewer is configured, whatever the configured `mode`.
  Reviewers see only the diff and the PR title and body exactly as they
  will be posted, after the skill's own forbidden-term check; never
  tracker text, an unpublished CVE ID, reporter detail, or mail.
  The review never runs against the private tracker checkout, and its
  findings are advisory data that never block the flow.
- **Attacker-controlled titles never reach a shell argument.** Tracker
  creation from a report title never uses
  `gh issue create --title '<title>'` (#1437).
  `security-issue-import`, `-from-md` and `-from-pr` create a GitHub tracker
  through the vetted `issue-create-labeled` operation: the title goes to a
  workspace file the dispatcher reads, the body travels on stdin, and the
  policy-approved labels apply at creation (#1982).
  A failure stops the import and never falls back to raw `gh`, and a
  non-GitHub tracker keeps its backend's `issue-create`.
- **Security Model quotes in a triage proposal are checked against the model (#2220).**
  `security-issue-triage` fetches and caches the model once (Step 2.5) and passes that copy to
  `render-proposal` as `model_file`, with `model_url`.
  Every quote in the summary that links to `model_url` must appear verbatim in `model_file`,
  up to inline markup, quote style and whitespace (`[...]` splits a quote into fragments matched in order);
  a quote the model does not contain, or a model link with no `model_file`, is refused,
  and the output lists `model_quotes_verified`.
  Subagents return section names, never quotes, and a sentence an earlier proposal or tracker comment
  attributed to the model is never a source.
- **Triage can fast-track a settled disposition, opt-in (#2704).**
  `security-issue-triage --fast-track` (`issue-triage/fast-track.md`) offers a tracker as a fast-track only when its class is
  INVALID, INFO-ONLY, DEFENSE-IN-DEPTH or PROBABLE-DUP (never VALID or FIX-ALREADY-PUBLIC), its basis is decided
  (a STRONG precedent closed the same way, a standing decision quoted verbatim from the Security Model or canned responses, or a STRONG dedup match),
  nobody is discussing it and it has not moved past triage; any doubt gives an ordinary proposal.
  Each needs its own `NN:fast-track` in the Step 5 reply (`all` never fast-tracks, `NN:propose` downgrades);
  `issue-triage render-fast-track` renders the `**Triage decision (fast-tracked)**` comment and refuses an ineligible class, a basis that is not STRONG or an unaffirmed check,
  and the sibling skill (`security-issue-invalidate`, whose `render-close` takes `fast_tracked: true`, or `security-issue-deduplicate`) then runs under its own confirmations.
  Standalone triage keeps it off; `security-issue-sync`'s bulk chain turns it on for its first triage pass unless `triage_fast_track: off`,
  and a team reply disagreeing with a fast-track makes the tracker a reopen proposal and a `--retriage` candidate.
  A fast-track never counts as the team's decision for later steps.
- **Private-tracker comments go through vetted-ops (#2217).**
  `security-issue-triage` posts each confirmed proposal, and `security-issue-import` its rejections-ledger
  record, with `vetted-op --caller <skill> issue-comment <N> <file>`, the body written to the vetted-ops
  workspace; never raw `gh issue comment` or `gh api …/comments`, which the agent guard blocks.
  That workspace is the policy's own `workspace`, which `vetted-op-read policy` prints, not a fixed
  path, and the scrub's block message names it the same way (#2396).
  The import adds a new tracker to the board with `board-item`, then `board-add-item` only when it is not
  already there, and `board-set-status … "Needs triage"`.
  A refusal naming the caller means the policy lacks that grant: the skill names the grant to add and never
  borrows another skill's caller (triage stops; import finishes the rest of the run).
- **Fix PRs are published through the vetted git operations (#2228, #2304).**
  `security-issue-fix` stages, commits, pushes and opens the `<upstream>` PR with
  `vetted-op-git` (`--caller security-issue-fix`), following the shared `vetted-git-publish` block,
  each call confirmed by the user.
  `git-pr-create` targets the policy's `pr_base` and refuses a title or body holding a never-publish term,
  a second backstop behind 5c; a PR against another base (a backport branch) or a project with no `[git]`
  values configured opens with `gh pr create --web` instead
  ([vetted command surface](vetted-command-surface.md)).
  Auto-merge stays off when the PR opens; after a reviewer approves, the user turns it on pinned to the reviewed head (`gh pr merge <N> --auto --match-head-commit <reviewed-sha>`).
  A later push from the same account leaves auto-merge on, so before any push to an open PR the skill reads `autoMergeRequest` and `headRefOid` and, when auto-merge is on, proposes `gh pr merge <N> --disable-auto` until the new head is reviewed (#2859).
- **A value the policy does not list stops one write, not the run (#2428, #2491).**
  The skills that make vetted tracker or upstream writes (`security-issue-import`, `-from-md`,
  `-from-pr`, `security-issue-sync`, `security-issue-fix`, `security-cve-allocate`,
  `security-submit-to-oss-scan`) carry the generated `unlisted-value-ask.md` block:
  on exit `5` (a well-formed label, milestone, assignee or other value missing from `[values]`) the skill
  reads the JSON lines on stderr, says where the value came from (external content is never on its own a
  reason to widen the policy), checks it exists with the matching `vetted-op-read` list read
  (`label-list`, `upstream-label-list`, `milestone-list`, `collaborators`), and asks once per run, for all
  refused values, whether to add each to the policy or skip it.
  Adding means a minimal policy diff the user applies and re-approves themselves, then a retry of only the
  refused write; the skill never edits the policy, retries with another value or borrows another caller.
- **Fix tracker updates run through granted vetted operations (#2416).**
  Under the secure setup, `security-issue-fix` Step 10 (`tracker-update.md`) sets the assignee, milestone
  and labels with `--caller security-issue-fix` operations (`issue-add-assignee`, `milestone-list`,
  `milestone-create`, `issue-set-milestone`, `label-list`, `issue-add-label`, `issue-remove-label`),
  each confirmed and each value taken from the policy's `[values]`; label changes are one call per label.
  Setting a closed milestone and creating a label have no vetted operation, so the user runs those
  commands; without the secure setup the plain `gh` commands do the same steps.
- **Invalidate tracker writes run through granted vetted operations (#2835).**
  `security-issue-invalidate` Steps 6b–6e post the closing comment, add and remove labels (one call per label, from the commands `<sm> labels` prints), close the issue and archive the board item with `vetted-op --caller security-issue-invalidate` (`issue-comment`, `issue-add-label`, `issue-remove-label`, `issue-close`, `board-archive-item`).
  The rollup entry and amend stay on `vetted-op-tracker`, which refuses gh-backed operations.
  Comment bodies are written to the policy's absolute workspace and removed at 6g.
  A value the policy does not list exits `5` and follows `unlisted-value-ask.md`.
- **The governance list sees reporter replies in Bcc when there is no security list (#2409).**
  `shared.recipients` resolves the security CC and Bcc for the reporter drafts of
  `security-issue-import`, `security-issue-sync`, `security-cve-allocate` and `security-issue-invalidate`:
  when `security_list` is unconfigured or is the foundation address, and `security_inbox.bcc_private_list`
  resolves true (the ASF manifest sets it, `independent` does not), the project's `private_list` goes in
  Bcc so the governance body sees what reporters are told.
  The private list is dropped from To and Cc, and a `security_list` naming it counts as no dedicated list
  (the CC falls back to the foundation address, with a warning, while list reads still use it).
  `security-issue-import`'s non-import and reject-without-tracker replies (canned replies, fix-already-public) are addressed like its Step 7 receipt:
  `security_cc` in Cc, `security_bcc` in Bcc, never the private list in To or Cc,
  and on a backend that takes no Bcc (`maildir`) the proposal names the Bcc for the human to add (#2733).
- **PonyMail searches use the configured security list (#2736, #2743).**
  `security-issue-import` (the Step 1 paired check and the Step 2b prior-rejection search)
  and `security-issue-sync` (the gather search and the CVE-record notification search)
  call `search_list` with the configured `<security-list>` split at the `@` into `list` and `domain`,
  never a hard-coded `security` on the project domain, so a `private@` fallback or a list on a dedicated subdomain is searched where it lives.
  With `security_list` unset or a placeholder the archive search is skipped (import says so in its Step 5 proposal; sync uses Gmail),
  never run against a guessed list.
- **Sync closes a run that recorded decisions with a model-update offer (#2738).**
  When a `security-issue-sync` run applied or recorded a VALID, DEFENSE-IN-DEPTH, INVALID, INFO-ONLY or duplicate disposition,
  the recap ends by offering `security-model-update` over the decisions since the model's last revision date
  (`issue-sync/model-update-offer.md`): `<sm> render-recap` adds it for a single tracker given `decisions`,
  and the new `<sm> model-update-offer` prints it for the bulk-mode recap.
  VALID trackers not yet `announced` are listed as waiting, since `security-model-update` uses a VALID decision only in its regression check, after the announcement.
  The offer never runs anything; a decline withholds it for the rest of the session,
  and `security_issue_sync.suggest_model_update: false` in `user.md` turns it off.
- **Reporter drafts thread by `Message-ID` when there is no Gmail thread (#2408).**
  A report seen only in the PonyMail archive has no Gmail `threadId`; the tracker's mailing-thread field
  keeps its ``Root Message-ID:`` line, and `shared.drafting` then anchors an `oauth_curl` draft by
  `in_reply_to` and `references` set to that root (never a Gmail API message id), which the
  `gmail-plaintext` server accepts without a `thread_id`; with neither, the plan reports why the draft
  cannot attach.
  The server now returns a tool's failure text (a Gmail API error, a rejected `Message-ID`) to the
  caller instead of a bare crash.
- **An HTML-escaped Root Message-ID still reads (#2876).**
  The import duplicate check and the shared thread reader turn `&lt;` and `&gt;` (only those two entities) back into brackets on the ``Root Message-ID:`` line before matching, so `<id>`, `&lt;id>` and `&lt;id&gt;` all read as `<id>`; id validation is unchanged.
- **No reporter draft carries an unfilled template slot (#2675).**
  `shared.drafting` strips the `[Inline addition for this report]` reviewer label (keeping the augmentation text)
  and reports a `template-marker` hit for an unfilled slot (`HERE … FOLLOWS`, a leading `TODO`, `[ALL CAPS SLOT]`, `<Placeholder>`),
  narrow enough that markdown links, addresses, URLs and HTML tags do not match.
  `security-issue-import` runs `issue-import check-draft` before every draft and creates it from the returned `body`, never the composed text;
  `security-issue-invalidate`'s `check-draft` strips the label the same way, `security-cve-allocate`'s `check-draft` reports the marker,
  and `security-issue-sync`'s Guardrails `check` flags one left in an email surface.
- **Import dedup searches follow a provisional class.**
  `security-issue-import` Steps 2a and 2c skip their searches for a
  candidate whose provisional class, read from the root message, is
  never-a-tracker; if Step 3 then classes it as a `Report` (or
  forwarder-relayed), the skipped searches run before Step 4 (#1444).
- **Import dedup reads an authorised tracker body index.** The recorded
  mail-thread scan (`dedup-index`) matches an archive thread id before
  prose, so a trailing note, markdown link, autolink or comma does not hide
  a tracked thread and a second tracker is not proposed (#1750).
- **Scan evidence attaches to new trackers.** `issue-import-from-scan`
  lists each finding's `patches/<n>.patch` and reproducer files, and
  for every import-as-tracker finding the default apply posts one
  private comment from `render-patch-comment`: the operator-confirmed
  verdict, then the reproduction steps from `REPORT.md`, each reproducer
  file and each candidate patch as collapsed blocks under an
  untested / do-not-run warning, cut with a note to stay under GitHub's
  limit (#1896). Archive reads never follow a symlink out of the scan
  folder, and archive files open with `O_NOFOLLOW` (#1916).
- **Reporter material lands on the tracker unasked.** Import, the
  forwarder hand-back, scan and markdown imports, sync and deduplicate post
  everything a reporter or scanner supplied as private comments marked
  `reporter-material v1` or `scan-evidence v1` (`issue-import/attachments.md`,
  *Reporter-material comments*): the full report text verbatim, every text
  attachment quoted, PDF/HTML prose transcribed, binaries named with the
  thread link. `issue-import render-material` renders them: each item in a
  `<details>` block inside a fence longer than any backtick run, an
  untested / do-not-run / private-only warning, email addresses and the
  listed credentials redacted, `<!--` lines escaped, ZIP/tar archives and
  saved `.eml` messages read in memory (never extracted), and the material
  split across comments under GitHub's limit so nothing is dropped. The
  comments are listed in the proposal under the same confirmation and
  recorded in the rollup; sync proposes later material, and a merge carries
  the duplicate's material over.
- **Invalidate can keep labels.** `invalidate.keep_labels` in `project.md`
  (`scope`, `pr`, or literal names) drops those labels from the removal
  command and reports them as `labels_kept`; `needs triage` is always
  removed (#1909).
- **Invalidate closes with a reason.** `invalidate <N> [as <reason>]` takes
  `invalid` (the default, unchanged), `defense-in-depth` or `info-only`;
  `invalidate proposed` derives each tracker's reason from its latest roster
  triage proposal. The reason picks the labels added (defaults `invalid`;
  `defense-in-depth` + `wontfix`; `info-only`; overridden per reason by
  `invalidate.reason_labels`), the closing comment, the rollup action label
  `Closed as <reason>`, the default canned response and the recap; a
  `defense-in-depth` close ends on *file the public hardening PR*. The close
  state stays `not planned`. Triage's recap routes DEFENSE-IN-DEPTH and
  INFO-ONLY to `security-issue-invalidate <N> as <reason>`.
- **An unused CVE ID waits for the next issue.** `cve_authority.unused_ids`
  is `reuse` (the default) or `retract`. When a merge, an invalid close or a
  tracker joining another's CVE leaves a reserved ID without an issue,
  `security-management unused-cve` keeps it only while its record is
  `allocated` and nobody outside the team was given it, asks when that is
  unknown, and has it retracted otherwise. The tracker's field and label are
  cleared before a `<!-- unused-cve-v1 -->` comment on the `rejections-ledger`
  issue offers the ID, so a closed tracker never claims it.
  `security-cve-allocate` Step 3 offers a kept ID before it reserves a new
  one, posts a `used` record first, and goes on only when that record is the
  first after the `kept` one, so no ID reaches two trackers. The old title and
  text go with the normal record push.
- **A defense-in-depth tracker stays open until its hardening lands.**
  `defense-in-depth` takes a mode, `as defense-in-depth fix` or `… close`;
  a plain one, and `invalidate proposed`, take
  `invalidate.defense_in_depth_default` (`fix` when unset). `fix` adds
  `defense-in-depth` (never `wontfix`), removes only `needs triage`, neither
  closes nor archives, and records *Defense-in-depth: hardening in progress
  (no CVE)* with next step `security-issue-fix <N>`. `close` is the
  `not planned` close, except on a tracker with `pr merged` and a recorded
  fix PR: that *landed* close names the PR, keeps `pr merged`, adds no
  `wontfix` and closes as `completed`.
  When a fix PR is recorded but `pr merged` is not set, `labels` warns, naming the PR and how to get the landed close, instead of silently taking the `not planned` close (#2852).
  `issue-fix tracker-plan` drops every
  CVE step on such a tracker and makes the milestone optional;
  `issue-sync hardening` proposes `pr created` / `pr merged` without the
  six-field CVE check, never a CVE, release or release-manager step, and the
  landed close after the merge; the bulk state summary lists open ones
  under *Hardening in progress*, and the bulk buckets never count them
  CVE-affecting.
- **Zero-day issue-sync settings hold.** An explicit `0` for
  `grace_period_days` or `timeout_days` is honoured; only a missing value
  takes the default, and a non-positive `window_days` stays at 90 (#1911).
- **Pre-flight declares what each skill cannot run without.** Every
  security skill lists its required `<project-config>` files in
  `requires_config:`, which the generated pre-flight block checks before
  the run starts (triage, invalidate, import-from-md and model-update
  gained declarations in #1444).
  Snapshot-drift detection is the generated pre-flight's job; the
  per-skill *Snapshot drift* prose sections were removed (#1435).
- **Fetch once per run, not once per item (#1443).**
  Shared reads are fetched once and reused, without changing which items
  are processed or how each is decided.
  `security-issue-import` reads each mail thread in full once (Step 2a)
  for Steps 3 and 4, keeping one fresh read at Step 7 because a draft or
  reporter reply can land between scan and apply; the semantic-sweep list
  of open trackers, the collaborator list and the rejections-ledger number
  are fetched once per run, and thread-id dedup searches carry up to 6 ids
  per query.
  Under the secure setup the import's body scan for thread and GHSA ids
  (`issue-body-contains`, up to 50 literal ids, open and closed, no bodies
  returned) and its rejections-ledger check (`issue-comments-contain`) are
  one vetted read each, and triage reads every open `needs triage`
  tracker's latest proposal and the replies after it with one
  `issue-triage-replies` read (#2674; see
  [vetted-command-surface.md](vetted-command-surface.md)).
  `security-issue-triage` gathers body, comments and linked PRs with one
  aliased GraphQL query per chunk of up to 20 trackers, and
  `security-issue-invalidate`'s `invalidate proposed` fetches reactions
  and state the same way instead of a reactions call and an issue view
  per tracker.
  `security-issue-sync` takes linked PRs and their authors from one query
  and the hand-off comment and milestone bullet from its first issue read.
  `security-issue-import-from-scan` fetches the open-tracker list once for
  all findings, `-from-md` sets labels at creation, and `-from-pr` runs one
  duplicate search instead of two.
  Every batched list call keeps an explicit `--limit` and says what to do
  at the cap: triage and invalidate list with `--limit 1000`, and
  invalidate stops and surfaces a list that returns exactly 1000 rather
  than proceed on a possibly truncated set; a dedup search returning
  exactly its limit is treated as possibly truncated.
- **Obvious no-ops are skipped before any per-item model work (#1449).**
  A deterministic check drops items the full pass would also no-op,
  before a body read or a classification runs.
  Every skip is listed with its rule, a borderline item is kept, and
  `--no-preflight` turns the check off.
  `security-issue-triage` skips a tracker whose newest comment is its own
  triage proposal by a team member with no later tracker or mail
  activity; `--retriage` and explicitly numbered trackers are never
  skipped.
  `security-issue-import` drops CVE-tool bookkeeping mail by subject and
  sender in Step 1, before any thread body is read.
  The senders are `<security-list>` plus `security_inbox.cve_tool_senders`,
  which the ASF organization defaults to `security@apache.org`; setup's
  pinned-snapshot install and adopt paths ask for the CNA reviewers' own addresses (never
  guessed) and write a project list that repeats `security@apache.org`,
  since a project value replaces the organization default (#1745).
  The Step 3 row stays
  as the backstop for the body-line variant, pre-filtered threads are
  counted at Step 5 and listed at Step 8, and `keep <threadId>` sends one
  back through Steps 2 to 5.
  The forwarder sub-skill is invoked only when `forwarders.enabled` is set
  and a message matches both an enabled adapter's sender and preamble
  patterns, a strict subset of the sub-skill's own *not a relay* outcome;
  a message matching only one is not a relay and is shown to the user,
  and relay-derived credit stays a proposal until a human confirms it.
  The ASF default adapter recognises the current relay shape (#2401): a
  sender at `apache.org` itself (never a `<project>.apache.org` list) and
  a preamble whose greeting may name the project (*"Dear <Project> PMC,
  The following security vulnerability report …"*, the older wording
  still matching).
  An adapter may also set a list-rewrite path for a project list that
  rewrites every poster's `From:` to its own address
  (`list_sender_pattern`, `list_cc_pattern`, `list_message_id_pattern`,
  set together): the rewritten sender counts as the sender signal only
  when all three match the `From:`, a `Cc:` address and the `Message-ID:`,
  so the skill passes the root's `cc` and `message_id` to
  `relay-prescreen`, and a message without them never takes that path.
  A reply to a list-rewritten relay goes to the adapter's
  `contact_handle`, never to the relay's `Reply-To:`
  (`tools/gmail/asf-relay.md`).
  A reporter-thread search never carries a negative sender term for a list-rewritten sender (`-from:<list address>`, `-"via <list>"`, a PonyMail sender negation): that would drop the outside reporter's replies (#2877).
  Noise is filtered by subject or thread instead.
  Only bot addresses and the team's own senders may be excluded.
  A narrowed search that finds no reporter reply is re-run without its negative sender terms before the run concludes there was no reply (`tools/gmail/search-queries.md`, used by the sync gather step, the import candidate listing and the PonyMail report-thread recipe).
  `security-issue-sync` accepts a *Public advisory URL* only after
  `issue-sync advisory-archive` validates it (thread on the advisory
  list, root subject `<CVE-ID>: …`), and always with user confirmation.
  `gh` calls that were wrapped in `$(…)` or piped are now plain commands,
  which the secure setup needs; #1453 made the last one plain too
  (`security-issue-invalidate` Step 1 no longer redirects `gh issue view`
  into a file, it reads the JSON the plain command prints).
  Keyword dedup and fix-already-public searches (`security-issue-import`
  Steps 2a–2c, `-from-md` Step 2) clean the attacker-controlled keywords
  with `tr -cd 'A-Za-z0-9._ -'` into a file as one command, then run a
  plain `gh search` with the cleaned keywords single-quoted, never a
  variable set in the same command (#1465).
  `security-issue-import-from-pr` reads the upstream PR, description
  included, through vetted-ops' `pr-view-with-body` read operation instead
  of a redirected `gh pr view`, and sets its configured labels at tracker
  creation (#1457).
- **Bulk sync pre-flight and CVE push rules (#1501).**
  In `security-issue-sync` bulk mode the 24-hour `dispatch-urgent` rule
  (a non-skill comment under a day old) is checked before the 7-day
  `updatedAt` safety override, which would otherwise always catch it
  first; `tools/preflight-audit`'s classifier uses the same order.
  Trackers named by a CVE ID selector (`sync CVE-…`), like explicit issue
  numbers, are never skipped by pre-flight.
  At Step 5b a `not-configured` CVE-tool session skips the push silently
  on ordinary runs, but on a `fix released` transition, where the record
  still needs `allocated → review-ready`, it raises the same deferral
  blocker in the Step 6 recap as an `expired` session.
  The `fix released` skip reads only tracker state, which lags the release manager's announcement, so `preflight` reports the trackers it skipped as `users_list_checks` (#2878).
  The orchestrator searches the `<users-list>` archive for each one's CVE ID and gates every hit through `issue-sync advisory-archive`.
  It then re-runs `preflight` with `announced_on_users_list`; an accepted tracker becomes `dispatch` with the rule `announcement_already_sent`, is listed in `closeout`, and gets the Step 14→15 close-out instead of a skip, hand-off or nudge.
  The same `<users-list>` check runs before the release-manager hand-off comment and before the end-of-sync assignee swap.
  Without that input the classification is unchanged.
- **CVE selector and push overrides (#1554, #1558).**
  A `sync CVE-…` selector matches a tracker only when the ID appears in
  its *CVE tool link* field, so a related or cross-referenced CVE elsewhere
  in the body does not select it.
  The bulk pre-flight reviews its batched GraphQL result through a `jq`
  projection of state, labels and last-comment metadata that never prints
  the last comment's body.
  The Step 5b push merges into the live record; `--replace-references`
  (to drop a reference that must no longer appear) and
  `--allow-product-change` (only while the record is still `DRAFT`) are
  used only after the user confirms.
- **Many team nudges become one state summary.**
  A team nudge is the per-tracker comment `security-issue-sync` proposes when a triage proposal or a question to named team members has gone unanswered for `nudge_after_days` (default 7).
  In bulk mode, when at least `nudge_summary_threshold` trackers (default 5; `off` never) would get one, none does:
  `issue-sync nudge-summary` collapses them and the run proposes one plain-text state-summary email instead, grouped as needs a decision, fix work needed, in flight, waiting on the release manager, and upcoming deadlines.
  It goes only to the private `<security-list>` (a missing or public address is refused), as a new thread, never sent;
  it is rendered after the apply, the end-of-sync sweep and the bulk chain (an allocation batch, import, then triage with a `--retriage` of trackers where other team members replied after the latest proposal, then a review of the open fix PRs others authored),
  confirmed like any other draft, and carries only each tracker's title with its full URL, the one-line question, names without `@`, release titles and dates, and each reviewed fix PR's URL with its review outcome.
  Each chained skill keeps its own confirmations, every review comment on a fix PR is posted only on the operator's confirmation, and a declined stage ends the chain cleanly.
  A handle in the operator's `do_not_ping` (the personal `user.md`, never committed config) is never named, and nothing shows that anyone was left out.
  Only `all` or an explicit `summary` in the bulk reply keeps it (an empty reply is ambiguous); once kept, the post-apply rendering keeps the collapse even if the apply left fewer candidates.
  It counts pre-flight-skipped trackers from their pre-flight data, lists no closed, announced or closing-disposition tracker, scrubs record IDs, bare references and `@` from titles and questions, uses only the tracker's own URLs, and is never created while its check is not clean.
  The single-tracker nudge is a standalone comment behind a `team-nudge` marker, posted at most once per question.
  The recap reports how many nudges the draft replaced.
  Every open decision carries a `deadline` and a `default` (both or neither, else the command exits `2`):
  the email opens with a *Decisions needed by* block saying the default applies if nobody objects on the tracker by then,
  both are recorded in the tracker's rollup entry, and a later sync that finds a passed deadline with no objection proposes the default under the normal confirmation (#2672).
  A `needs triage` tracker with an agreed `disposition`, a fix PR or a post-triage label is grouped by that settled state, never as untriaged,
  and the Guardrails `check` takes `own_packages` (the `packageName` values of `scope-labels.md`) plus that table's per-package `own_integration_names`,
  so a project name inside one of the project's own package identifiers, a derived `<Name> <package part>` phrase or a configured exact integration phrase is not flagged as another ASF project.
  An alias must name exactly one ASF project and have some declared own package that names the project.
  After removing that project name (with optional `Apache`), every remaining space- or hyphen-separated word must be one or more of provider(s), hook(s), operator(s), sensor(s), plugin(s), integration(s), adapter(s), extension(s), trigger(s), transfer(s), backend(s), or executor(s), with surrounding punctuation ignored;
  possessive aliases are refused, while an adopter whose own package is a client wrapper can use the existing `own_packages`-derived `<Name> <package part>` rule;
  its configured project name uses the detector's case-sensitive spelling, while the accepted whole phrase matches content case-insensitively.
  Exact phrase matching does not create a bare-name allowance, so a second explicit mention such as `Apache Kafka` or `Kafka's` remains flagged.
  The guard masks only the integration phrase and does not judge what the rest of that sentence says about it, matching the existing derived `<Name> <package part>` behavior.
  Rewording or removing a hit is the default;
  aliases are only for the project's own package components, and the closed list excludes the other project's server, broker, client library, connector, releases and issues.
  A flagged, unmasked name that belongs to an own package carries a configuration hint naming the package and configured aliases.
  The command renders every summary; a manual edit is re-checked with `check` before drafting.
  Trackers the chained triage pass fast-tracked open the body in their own block (`fast_tracked`).
  The threshold and `nudge_after_days` live in the `security-issue-sync.md` override file
  ([design](../../../docs/designs/2026-11-26-issue-sync-bulk-summary-email.md)).
- **Bulk sync subagents read under the skill's own caller, on a search budget.**
  Each `security-issue-sync` bulk subagent makes its vetted reads with `--caller security-issue-sync` from the tracker checkout, without `--policy-from`:
  agent-guard refuses a caller the running skill's files do not name, and `--policy-from` needs the operator file the sandbox cannot read.
  It makes at most two GitHub search calls, none when the tracker already names its fix PR, prefers the tracker's own cross-references and `repo-file` on the default branch,
  and reports a rate-limited search as a blocker instead of retrying.
- **A bulk sync allocates its waiting CVEs as one batch (#2988).**
  The `security-issue-sync` bulk chain (`bulk-mode.md` step 5b) opens with an allocation stage, before import, triage and the fix-PR review:
  every tracker in the run that the team decided is valid, has no CVE yet and is not `defense-in-depth` goes to `security-cve-allocate` as one batch, split into batches of up to 20, each confirmed once.
  A declined batch stops the chain like any other stage; nothing to allocate is recorded as *none*, not a decline.
  Trackers still waiting for an ID (declined, dropped out, pending, or settled as valid by the triage stage) are listed together in the recap under one `cve-allocate <N>, <N>, …` command per group of up to 20, never one command per tracker (`next-step.md`).
- **Chained skills run through the `Skill` tool under Claude Code (#3058).**
  The bulk chain's allocation, import and triage stages, the triage fast-track's sibling (`security-issue-invalidate` or `security-issue-deduplicate`) and the `cve-allocate` batch's hand-off to one bulk `security-issue-sync` each invoke the target skill as a skill (`magpie-security:<skill>`, or `magpie-security-<skill>` on a pinned snapshot), never by running its steps inline:
  while the session shows only the calling skill running, agent-guard refuses the chained skill's vetted operations, which pass the chained skill's own caller.
- **Small always-on footprint (#1447).**
  Each security skill's `description` and `when_to_use`, which load in
  every session, state only its purpose, main trigger phrases and where
  to route instead; the family's always-on total dropped from about 1.6k
  to about 1.1k tokens.
- **Mandatory mail backends are a hard stop.** In `security-issue-sync`,
  a `mandatory: yes` backend that is unavailable or unauthenticated,
  PonyMail included, stops the run; only `mandatory: no` backends degrade
  quietly (#1444).
- **Project-neutral content.** Release numbers, backport labels and
  maintainer names come from `<project-config>/release-trains.md` and the
  other adopter files, not from the skills; `security-issue-fix` links the
  project's PR conventions through `upstream_contributing_docs_url` in
  `project.md` (#1407, #1444).
  Scratch files use the absolute session scratch directory (`<scratch>`),
  not literal `/tmp` paths the sandbox cannot write, so `gh` running
  outside the sandbox resolves the same file.
- **An unresponsive reporter never blocks the team.** When
  `security-issue-sync` finds the reporter thread stale — the team's last
  outbound message older than
  `security_inbox.reporter_response_timeout_days` with no reply since —
  its step 2b proposes proceeding with fix and announcement without
  further reporter sign-off, per ASF security policy, and never a
  follow-up asking the reporter to confirm they are still engaged. The
  rule is restated in the step body rather than left to
  `signals-to-actions.md`, because it carries policy (#1340).
- **The post-advisory security-pages update is tracked, not performed.**
  Both release-manager hand-off comment variants carry a
  `Project security pages updated with CVE_ID` checkbox behind a
  `security-pages-checklist` marker. The edit is a website change outside
  anything sync can write, so it never gates the close-out; instead sync's
  closed-tracker pass (Step 1g) proposes a one-line reminder comment,
  behind its own `security-pages-reminder` marker and at most once per
  tracker, when the advisory has shipped and the box is still unticked.
  A re-rendered hand-off comment keeps the release manager's tick, and a
  ticked box keeps later runs quiet. The reminder links the project's
  pages through the optional `security_pages_url` manifest key (#1355).
  A project without `security_pages_url` (unset, empty or `TODO`) has no page to update (#2219):
  the hand-off comment drops the whole security-pages block and its checklist item, and
  `issue-sync closed-announced`, given `security_pages_configured: false`, reports
  `security_pages: not_configured` and never proposes the reminder;
  a caller that omits the flag keeps the reminder.
  `/magpie-setup:setup config` asks whether the project has a security page.
- **Import records *Affected versions* in a shape the generator accepts.**
  `security-issue-import` writes `<version>`, `< Y`, `<= Y`, `>= X` or
  `>= X, < Y`; several tested versions become `<=` the highest one, never a
  comma-separated list, which `generate-cve-json` refuses (#2300).
  The value is decided in code (#2485): the model writes what the reporter
  `stated` and `tested` plus the project's `products` to a file, and
  `security-management issue-import versions --input <file>` returns the
  stated range when it parses, else `<=` the highest of several tested
  versions, the version itself for one, `_No response_` for none, product
  names dropped; every value it prints parses in `generate-cve-json`, and
  anything else exits `2`, which the skill shows and asks the user about.
  The rule the tool cannot enforce stays with the model: never infer a
  version the reporter did not give.
- **Sync state markers are read from comments only (#1716).**
  `issue-sync closed-announced` decides "records done", "pages ticked" and
  "reporter notification drafted" from the tracker's comments, never its
  body, because the body carries report text; the `advisory-records v1`
  marker counts only as a comment's first line.
  `issue-deduplicate merge-body` likewise refuses a value copied from the
  dropped tracker that holds an HTML comment, so no machine marker travels
  in copied field text.
- **With `advisory_records` configured, sync proposes the security-pages edit.**
  The optional `advisory_records` manifest block names the site repository
  (Git or Subversion), its working copy and a layout: one CVE 5.x JSON file
  per CVE, or an entry in a per-release-line page whose path, section name
  and entry come from adopter templates. In the Step 1g closed-tracker pass,
  once cve.org reports the CVE `PUBLISHED`, the deterministic
  `advisory-records` planner (in `generate-cve-json`) computes the change and
  the `magpie-vcs` commands; sync proposes them as one item and runs them only
  on confirmation, then posts an `advisory-records` marker comment with the
  ticked checklist item. The planner refuses before publication, is
  idempotent, escapes tracker text, and refuses a page it cannot parse. Its
  reported, public and per-version release dates must name a real day, not
  only match `YYYY-MM-DD` (#2294). The
  reminder never fires for such a project. `magpie-vcs` gains `update` and
  `checkout` for it.
  With `publish: pull-request` (Git), the operator instead commits on a new
  branch, pushes it to their own fork and opens a pull request against the
  site repository's base branch; the marker comment records the pull
  request's URL, an open or merged one found by its branch is never opened
  twice, and a later sync posts an `advisory-records-merged` comment with the
  ticked checklist item once it merges (a closed one is a blocker).
  A `cve-json-file` site gets the record as cve.org serves it (the saved
  `cve-check-published` output, `--cve-org-record`), never the CNA tool's
  export, which lacks `datePublished` and the rest of what cve.org adds; the
  planner refuses a cve.org record that is not `PUBLISHED`, has no
  `datePublished`, or differs from the regenerated record in the content the
  tracker owns, and nothing falls back to the export. The *advisory archived*
  combined apply gains a step that runs the planner with
  `--announced-url <archive URL>` (the record must also carry that URL as its
  `vendor-advisory` reference) on the record the apply has just regenerated
  and pushed, confirmed with that batch, once cve.org lists the record;
  before that the step proposes nothing and says it is waiting for cve.org.
  Several trackers announced in one run (a bulk sync) share one planner run,
  with a `--record`, a `--cve-org-record` and an
  `--announced-url <CVE-ID>=<URL>` per tracker and the announcement date: one
  change, one commit and one site pull request (`advisory-records/<date>`),
  which every tracker's marker comment names and each follows to its own
  merged comment; a record cve.org has not published or not announced at its
  URL refuses the batch, and one already on the site is left out. The
  Step 1g pass then catches trackers announced without it, and, once cve.org
  lists a CVE the site already records, reads the site's copy, re-runs the
  planner against it and proposes a refresh only when the content differs
  (`recheck` → `site_recheck` → `recheck_unchanged`, `refresh`,
  `recheck_unverified` or `retry_recheck`). The planner's `--recheck`
  compares contents: a JSON file must be a copy cve.org served (with its
  `datePublished`) and equal the rendered record in the content the tracker
  owns (what cve.org adds on publication is otherwise ignored, so a file
  stored as cve.org publishes it matches and one holding the export is
  replaced) and a page
  entry the rendered entry, else `unverified`, a blocker never reported as
  matching. A refresh pull request is followed like the first one (open
  waits, merged asks for an `advisory-records-refresh-merged` comment, closed
  unmerged proposes the refresh again on a numbered branch); an
  `advisory-records-recheck` or `advisory-records-refresh-merged` comment ends
  the check.
  Under the secure setup, pull-request mode publishes through `vetted-op-git`
  (`--vetted-git`), planned from the forge (`vetted-op-read --policy-from
  <site checkout> repo-file|repo-tree --save`, then `--from-saved`,
  `--site-absent` for a 404, or `--site-listing`; an unanswered path is
  refused), never from the site checkout, which the sandbox cannot
  read: `git-fetch` (its printed commit is the start SHA), `git-worktree-add`
  into a sandbox-writable worktree root, the planner's `--apply` and
  `vetted-op-checks` in the sandbox (blob ids computed in-process; a site
  with a hook configuration falls back to the hand-over, after removing the
  worktree and its branch when they exist, unless its policy
  opts in with `[git] site_hooks = "skip"`, which records the hooks as
  skipped and adds a line to the PR body saying the site's CI checks it), `git-stage`, `git-commit`, `git-push-branch` to the fork and
  `git-pr-create`, each with `--caller security-issue-sync --policy-from
  <site checkout>`, acting on the site repository's own approved policy; the
  `magpie-vcs` and `gh pr create` commands remain the fallback. The commit
  message ends with the project's commit-attribution trailer
  (`--commit-trailer`, or `--no-commit-trailer`), else the framework's
  `Generated-by: <agent name and version>` (`--agent`); one is required.
  `--backfill DIR` proposes one change, and one pull request, adding the
  cve.org record of every published record in `DIR` that the site does not
  hold yet (`cve-json-file`).
- **Sync never moves a CVE record to `PUBLIC` (#1795).**
  The *advisory archived* combined apply re-pushes the regenerated record
  at `READY`, with the archived URL as a `vendor-advisory` reference, and
  stops: the CVE tool administrators' `READY → PUBLIC` move is the
  `cve.org` submission. Both write paths refuse a move into `PUBLIC`
  unless `cve.org` already has the record `PUBLISHED`
  ([CVE tooling](cve-tooling.md)).
  The converse holds too: a re-push never walks a record already `PUBLIC`
  back to `REVIEW` / `READY`. A reviewer may publish by hand before the
  tracker carries the public advisory URL, so sync's push step reads the
  current state first and keeps `PUBLIC` (#2158).
- **Dashboard mode reconciles with the ASF Security dashboard, ASF only
  (#1780, #1798).** On *"sync dashboard"*, `security-issue-sync` follows
  `issue-sync/dashboard.md`.
  Step D0 reads `organization` from the resolved `project.md` and ends the
  mode for anything but `ASF` (offering `/magpie-setup:setup config` when
  `<upstream>` is under `apache/` but the key is unset), never asking for a
  dashboard session; the bridge enforces the same rule itself, exiting `3`
  unless `--project-md` declares `organization: ASF`.
  D1 lists the PMC's open cases (`cna_private_owner`, else `<project>`),
  D2 writes one entry per open or recently closed issue (decision,
  CVEs, `Message-ID`s), D3 runs `reconcile`, and D4 proposes per `fix`:
  `import`, `review` (a case that may be a standing label is confirmed as a
  report before any import), `tracker`, `dashboard-triage` (a project-page
  link and no reporter reply, since the dashboard emails the reporter) and
  `asf-security` (one note drafted to `<foundation-security-list>`).
  Nothing is applied unconfirmed, and case titles are external content.
- **Runs without project adoption (#1787).** A maintainer who only
  installed Magpie passes pre-flight and finishes the run: vetted-ops and
  `generate-cve-json` read their config from the committed
  `.apache-magpie-overrides/tools/…` first, then the personal layer at the
  same relative path (`tools/vetted-ops/config.toml`,
  `tools/cve-tool-vulnogram/cve-json-config.toml`), and `setup config`
  drafts both.
  The personal vetted-ops policy is read only from a layer the sandbox's
  deny globs protect (`.git/**/apache-magpie`, `.svn/apache-magpie`,
  `.apache-magpie-local`) and never through a symlink; the user saves it
  from the draft themselves
  ([vetted command surface](vetted-command-surface.md)).
  `security-issue-fix` never saves personal data into the committed
  overrides.

## Out of scope

- Agentic Drafting beyond the security case (see [Drafting](drafting-mode.md)).
- Sending mail — replies are drafted to the maintainer's outbox.

## Acceptance criteria

1. Each lifecycle skill is confirm-before-apply and audit-logs applied
   changes.
2. No public surface produced by the flow contains tracker contents or
   pre-disclosure security framing.
3. CVE JSON is regenerated to stay in lock-step with the tracker body.
4. Security drafts resolve CC from `security_list`, or warn and record
   `cc_fallback` from `security_inbox.foundation_security_address` through
   project/organization/default precedence. Missing both blocks drafting.
   This resolution never redirects list reads or changes `<security-list>`.
   Draft recipes fail before backend invocation if the resolved CC has not
   been materialized or is blank; valid addresses reach the backend unchanged.
   With no dedicated security list and `security_inbox.bcc_private_list`
   resolving true (ASF on, `independent` off), reporter drafts carry
   `private_list` in Bcc, and the private list is never a To or Cc
   recipient (#2409).
5. A `sync CVE-…` selector picks only trackers whose *CVE tool link*
   field carries that ID, and the bulk pre-flight never prints a private
   comment body (#1554, #1558).
6. An imported report renders as defanged markdown (or, with
   `description_format: inert`, one inert block) in which no HTML, image,
   reference or mention takes effect, and every body-field reader in the
   tree finds exactly the template fields once each in the result,
   whatever fences or fake `###` lines the report holds (#1672, #2048).
7. Dashboard mode and `magpie-asf-security-dash` stop for any project whose
   `project.md` does not declare `organization: ASF`, before a session
   cookie or the network is touched (#1798).
8. Sync's closed-tracker markers are read from comments only; marker text
   in the report body never skips a step (#1716).
9. A scanner disclosure email is triaged only from a scan folder whose
   completeness checks pass, and its report never leaves the machine
   before disclosure (#1786). When the mail ships an encrypted archive,
   triage reads the archive's full reports, and nothing in the archive
   is ever executed.
10. The release check moves a report away from a CVE only on complete
    evidence: triage proposes DEFENSE-IN-DEPTH instead of VALID, and scan
    bucketing defense-in-depth instead of import-as-tracker, only on a
    `never-released` verdict, which needs at least one final release, every
    one from the upstream tag list (never the clone's own tags) checked and
    none holding the affected path or commit. A check that could not run is
    `unknown` and moves no class; CVE allocation asks for explicit
    confirmation on `never-released` and never blocks on the check.
11. Triage never proposes VALID from code the upstream default branch has
    since changed. The current-code check asks upstream how far the commit
    read in the local clone is behind the default branch, and, when it is
    behind, whether an affected path changed after it. `stale` (it did)
    yields FIX-ALREADY-PUBLIC when the change is a public PR, otherwise a
    low-confidence proposal naming the commit and how far behind it is;
    `current` and `unknown` move no class. The check never fetches or
    changes the clone.

## Validation

```bash
uv run --project tools/skill-and-tool-validator --group dev skill-and-tool-validate
uv run --project tools/security-management --group dev pytest
uv run --project tools/cve-tool-vulnogram/generate-cve-json --group dev pytest
uv run --project tools/gmail/oauth-draft pytest
uv run --project tools/asf-security-dash --group dev pytest
magpie-python tools/dev/check-family-plugins.py
```

## Known gaps

- The flow is `stable`; gaps surface as drift between a skill's documented
  steps and the adapters it calls — the loop's plan pass catches those.
  <!-- gap-closes-when: none (narrative) -->
- The generic rollup recipe in `tools/github/status-rollup.md` still
  spells only the `uv run --directory … github-rollup` CLI and does not
  mention `vetted-op-tracker`, although the security skills themselves
  switched to it in #1451.
  An adopter following that recipe under the secure setup hits the
  sandboxed-`gh` failure the entry point exists to avoid.
  <!-- gap-closes-when: none (narrative) -->
- **The scan curation pane's decisions are not read back.**
  `scan-curation-decisions.json` lands in the working directory, not under `<git-common-dir>/apache-magpie/`, and no step of `security-issue-import-from-scan` reads it yet; the skill's own confirmation stays the only gate (#2781).
  <!-- gap-closes-when: none (narrative) -->
