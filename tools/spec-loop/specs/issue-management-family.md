<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Issue-management family
status: experimental
kind: feature
mode: Triage
source: >
  MISSION.md § Technical scope (Triage). triage-mode.md § Known Gaps
  ("General-issue triage lacks the dedupe, stale-handling, and
  backlog-dashboard coverage the security side already has").
  docs/issue-management/README.md. Implemented by issue-triage,
  issue-reassess, issue-reassess-stats, issue-reproducer,
  issue-fix-workflow, issue-stale-sweep, issue-backlog-stats,
  issue-deduplicate, and issue-board-sync, shipped in plugins/magpie-issue/skills/<alias>/ and
  linked from skills/issue-<alias>.
acceptance:
  - Every issue-management skill is read-only or proposes-then-confirms;
    none applies a label, comment, or close without explicit maintainer
    confirmation.
  - issue-fix-workflow produces a branch, commits, and test results; it
    opens a PR only as a draft, through `gh pr create --web --draft`, when
    `--draft-pr` was passed and the maintainer confirms, and runs the
    adversarial review first.
  - issue-backlog-stats and issue-reassess-stats are strictly read-only;
    no tracker state is mutated.
  - issue-board-sync changes project boards only, after the maintainer
    confirms that board's plan; it never edits an issue or pull request.
  - All family skills validate under skill-and-tool-validate with no errors.
  - docs/modes.md Agentic Triage and Agentic Drafting tables carry each shipped
    issue-management skill.
---

# Issue-management family

## What it does

Groups the skills for maintaining a project's general-issue tracker into a
named family. The family covers per-issue work, pool-level sweeps, backlog
hygiene, duplication resolution, and read-only reporting — mirroring the
depth the `security-issue-*` family already provides for the confidential
tracker.

The canonical lifecycle a maintainer walks:

1. **Agentic Triage** a candidate pool of open issues → classification + disposition.
2. **Reproduce** a code-level bug to confirm it → structured verdict.
3. **Draft a fix** for a triaged confirmed bug or feature → branch +
   commits + test results for human review and push.
4. **Reassess** a pool of resolved or EOL issues → silent-fix and
   partial-fix surfaces.
5. **Stale-sweep** the backlog → classify dormant issues; post notices on
   confirmation; close on second confirmation.
6. **Deduplicate** two open issues with the same root cause → propose merge;
   execute on confirmation.
7. **Sync the boards** → propose column, lane, add and archive changes per
   project board; apply on confirmation.
8. **Dashboard** (backlog stats / reassess stats) → read-only aggregate view
   of tracker health.

Each skill is independent; a maintainer may use any subset depending on
the project's workflow. The skills share a common adopter-config scaffold
and a consistent propose-before-act discipline.

## Where it lives

- Plugin: `plugins/magpie-issue/`, the issue family, with its docs in `docs/issue-management/`; every skill under its `skills/`, and each skill's eval suite, maps here.
Every skill ships in the `magpie-issue` plugin under
`plugins/magpie-issue/skills/<alias>/` (`triage`, `reassess`,
`reassess-stats`, `reproducer`, `fix-workflow`, `stale-sweep`,
`backlog-stats`, `deduplicate`, `board-sync`), and `skills/issue-<alias>` links to it.
Since #1400 each `SKILL.md` keeps its gates, hard rules and safety rules
inline and moves golden-rule elaboration, backend tables and reference
material into siblings such as `golden-rule-details.md`, `link-form.md`,
`clickable-references.md`, and `security-screening.md`; the behaviour is
unchanged.

- Skill: `issue-triage` — sweeps the configured candidate pool, classifies
  each issue against the project's disposition criteria (BUG /
  FEATURE-REQUEST / NEEDS-INFO / DUPLICATE / INVALID / ALREADY-FIXED),
  and proposes a disposition for maintainer confirmation before any write.
  To find recent fixes, it runs `magpie-vcs log` separately for the issue key
  and each cited path since filing, then combines the results by revision.
  A proposed fix must appear in the history of the cited path.
  Ships `mode: Triage` + `experimental`.

- Skill: `issue-reassess` — sweeps a configured pool of resolved or
  end-of-life issues and re-assesses each against the current default
  branch, surfacing silent fixes and partial fixes for re-opening or
  closing. Read-only on the tracker until confirmation.
  After the reproducer resets the checkout, only exit 0 from `magpie-vcs clean`
  allows the campaign to advance to the next issue.
  Ships `mode: Triage` + `experimental`.

- Skill: `issue-reassess-stats` — read-only dashboard over a directory
  of `verdict.json` artefacts produced by `issue-reassess` campaigns.
  Surfaces a health rating, classification distribution, partial-fix
  surfaces, oldest-unresolved buckets, and per-component breakdowns.
  Output is HTML by default; Markdown fallback available. No tracker
  state is mutated. Ships `experimental`, outside MISSION mode taxonomy.
  `tools/dashboard-generator/reference.py` is the deterministic, stdlib-only
  alternative for CI-rendered dashboards; since #2489 it is a full
  implementation (the Groovy reference is removed) and reads campaign
  directories in sorted order, so its output is reproducible.

- Skill: `issue-reproducer` — for a single issue identifying a code-level
  bug, extracts the reporter's example code, adapts it to run on the
  current default branch, executes via the project's configured runtime,
  and composes a structured reproduction verdict. Read-only on the tracker;
  never posts a comment. Ships `experimental`, outside MISSION mode taxonomy.
  Pre-flight checks the upstream checkout with `magpie-vcs clean`.
  Only a dirty result can be waived with `--allow-dirty`.
  Its failure-mode table lives in `failure-modes.md`, read only when a
  failure mode occurs (#2508).

- Skill: `issue-fix-workflow` — drafts a fix for a triaged confirmed issue:
  failing regression test, smallest production change, targeted test run,
  commit message, and PR-description template. Hands back a branch and
  commit summary. An optional Step 9 opens a draft PR only when
  `--draft-pr` was passed and the maintainer confirms after the hand-back
  (`draft-pr-procedure.md`), after the shared pre-PR adversarial review in
  its sibling `pre-pr-adversarial-review.md`. Ships `mode: Drafting` +
  `experimental`.

- Skill: `issue-stale-sweep` — sweeps open issues for inactivity past
  configurable thresholds, classifies each as `REQUEST-UPDATE` (activity
  nudge) or `CLOSE-STALE` (pre-close notice), posts one comment per issue
  on maintainer confirmation; closures require a separate explicit
  confirmation step. Ships `mode: Triage` + `capability: capability:triage`
  + `experimental`.
  On GitHub the sweep asks for the oldest issues first, dated `warn_days` back in UTC, so a large repository does not lose its oldest issues to the limit; a pool of exactly 1000 is called partial (#3517).

- Skill: `issue-backlog-stats` — read-only maintainer dashboard over the
  open issue backlog. Surfaces age distribution, triage-rate trends,
  component pressure, and stale-fraction without modifying any tracker
  state. Ships `mode: Triage` + `capability: capability:stats`
  + `experimental`.
  Its closed-this-window count is queried by `closed:>=<since>` (UTC), and a list that returns exactly its `--limit` is reported as partial (#3517).
  On Jira, it and `issue-stale-sweep` tell open from closed by status
  category, so an issue closed as Resolved or Closed is not open (#3428).
  Each open issue gets exactly one triage class (`UNTRIAGED`, `TRIAGED`,
  `IN-PROGRESS`, `SKIP-SECURITY`); staleness is not a class but the
  separate `is_stale_candidate` boolean (`days_since_updated >= warn_days`),
  so an issue keeps its real class and the `stale_candidate` bucket, the
  pressure score and the untriaged funnel all read the boolean (#1753).

- Skill: `issue-deduplicate` — identifies two open issues with the same root
  cause, drafts a merge rationale and cross-link comment, and proposes
  closing the duplicate after the maintainer confirms. Never closes without
  explicit confirmation. Ships `mode: Triage` + `capability: capability:resolve`
  + `experimental`.
  Under Claude Code the plugin also ships a mod,
  `plugins/magpie-issue/hooks/duplicate-picker.ts`, wired through
  `hooks/hooks.json` with its types in `hooks/types.ts` and `types.d.ts`
  (part 1 of #2075; part 2 wires the candidate-payload session reader and skill integration).
  The same module also registers the issue sweep progress band from
  `hooks/issue-sweep-band.ts` (#2272);
  see *The issue sweep progress band is additive* below.
  It also registers the stale-sweep curation pane from
  `hooks/stale-sweep-pane.ts` (#2847): `issue-stale-sweep` stages
  `.magpie-issue-stale-candidates.json`, the pane records the maintainer's
  picks in `.magpie-issue-stale-decisions.json` (bound to the candidates
  file by its SHA-256), and Step 5 reads them only as pre-selections:
  the confirmation stays mandatory.
  It also answers a zero-token `/magpie-backlog-stats` (`hooks/backlog-stats-command.ts`, #2815):
  the command reads `gh issue list --state open --limit 200 --json number,createdAt,updatedAt,labels` and prints a Markdown dashboard with the open count,
  age buckets (<7d, 7–30d, 30–90d, >90d),
  issues stale for 30 days or more,
  and a `healthy` / `watch` / `needs-attention` verdict from the stale ratio and the >90d count.

- Skill: `issue-board-sync` — brings the GitHub Projects boards named in
  `board-sync.toml` in line with their issues and pull requests.
  The rules run as code in `tools/board-sync` (stdlib only, never calls
  GitHub): it lists the vetted reads a run needs, then plans from the saved
  answers and writes one request file per batch, archiving last.
  Closed items go to the done column and are archived; open pull requests go
  to review; an open issue moves to in progress only when an open pull request
  closes it or some of its sub-issues are done; an empty swimlane is filled
  from the labels by the configured order; open items in scope are added.
  A lane that is set, a `keep` column and an item somebody archived are never
  overridden, and hints (looks finished, only mentioned by a pull request) are
  reported for a person to decide.
  A board that holds an item from a repository the configuration does not list
  is refused as a whole without naming the item, so a private tracker's board
  is never planned; `security-issue-sync` keeps that one.
  Magpie's own boards are in `.apache-magpie-overrides/board-sync.toml`.
  Ships `mode: Triage` + `capability: capability:triage`.

- Family README: `docs/issue-management/README.md` — family overview,
  mode boundary with `pr-management-*` and `security-issue-*`, and a link
  to the adopter scaffold index. Its install page,
  `docs/issue-management/install.md` (*Install & first runs*), carries the
  `/plugin install` line, the generated *Before the first run* config table
  and *Try these first*; `tools/dev/check-doc-sync.py` requires that page
  for every live family.

- Adopter config (templates in `plugins/magpie-setup/templates/`, which
  `projects/_template/` links to): `project.md`,
  `issue-tracker-config.md`, `scope-labels.md`, `release-trains.md`,
  `canned-responses.md`, `runtime-invocation.md`,
  `reassess-pool-defaults.md`, `reproducer-conventions.md`,
  `stale-sweep-config.md`, `board-sync.toml`.

## Behaviour & contract

- **Read-only or propose-then-confirm.** Agentic Triage-mode skills never write
  a label, comment, or state change without the maintainer typing a
  confirmation. The single exception class — dashboard skills
  (`issue-backlog-stats`, `issue-reassess-stats`) — is unconditionally
  read-only; they emit a rendered report, never a tracker write.

- **GitHub issue writes.** `issue-triage` and `issue-stale-sweep` post approved comments sequentially through `repo-issue-comment` under their own caller names.
  The policy's upstream must match the project's upstream and its GitHub issue tracker.
  Each comment uses a fresh file in the policy workspace.
  Record the returned URL and stop on refusal, failure or uncertain delivery without retrying or switching to a direct write.
  Only `issue-stale-sweep` uses `repo-issue-close` with reason `not planned` after the notice and the second confirmation for that issue.

- **Dual-confirm for closures.** `issue-stale-sweep` and
  `issue-deduplicate` require a first confirmation to post a notice or
  cross-link comment, and a second explicit confirmation before any issue
  is closed. Closing is never implied by the first confirmation.

- **Draft, never on autopilot.** `issue-fix-workflow` produces a local
  branch with commits and test results, and the hand-back artefact is its
  terminal output by default.
  With `--draft-pr` and an explicit confirmation after the hand-back, Step 9
  shows the proposed title, body and diff, runs the configured
  [adversarial reviewers](adversarial-review.md) over the change, and opens
  a **draft** PR from the user's fork with `gh pr create --web --draft`, so
  the maintainer submits it in the browser.
  It never opens a non-draft PR, never pushes to a contributor's fork, never
  posts to `<issue-tracker>`, self-assigns, or transitions workflow state,
  and never merges.

- **Evidence-only for reproducer.** `issue-reproducer` extracts and runs
  code; it never posts its verdict to the tracker. The reproduction
  package (code + runtime output + verdict JSON) is written to the local
  evidence directory; the maintainer decides what to do with it.

- **Point-in-time sweeps.** Pool-sweeping skills (`issue-triage`,
  `issue-reassess`, `issue-stale-sweep`) process a bounded candidate pool
  per run. They do not persist incremental sweep state between runs; each
  run is a fresh snapshot of the configured pool.
  Without a selector, `issue-triage` takes its pool from the *triage pool* query under *Default query templates* in `issue-tracker-config.md`.
  Unless given issue numbers, `issue-stale-sweep` drops issues carrying an `exclude_labels` label,
  then applies the selector's filter, else `default_component_filter`, both from `stale-sweep-config.md` (#3255).

- **Within-tracker deduplication only.** `issue-deduplicate` resolves
  duplicate pairs within the same tracker. Cross-tracker duplicates (e.g.,
  the same bug reported in both a JIRA project and GitHub Issues) are out
  of scope.

- **The duplicate candidate picker pane is additive.**
  Under Claude Code, the mod hydrates candidate duplicates from `.magpie-issue-candidates-<target>.json` into an interactive UI pane, allowing maintainers to curate matches (Keep Target, Set as Kept, Dismiss, Restore, or Toggle Kept).
  Staged curation choices are written to `.magpie-issue-decision-<target>.json` with a SHA-256 payload digest before any mutation is proposed.

- **The issue sweep progress band is additive.**
  Under Claude Code, `hooks/issue-sweep-band.ts` keeps a session atom of sweep progress
  for `issue-triage`, `issue-stale-sweep` and `issue-backlog-stats`
  and renders it above the prompt (`ui.render` on `AbovePrompt`) with no model turn (#2272).
  It reads only the Bash commands the agent runs, never their output:
  a sweep invocation or `gh issue list` starts it (total from `--limit` / `-L`, default 10),
  `gh issue view` moves the focus,
  and `gh issue edit --add-label`, `gh issue close` and `gh issue comment` count label, close and comment commands.
  Vetted `repo-issue-comment` and `repo-issue-close` commands count only for the matching sweep.
  The write lock identifies the active skill after a list or a prior stats run.
  Without a lock command, a plain list takes its skill from the first vetted write.
  A notice, pre-close read and close advance the issue count only once.
  A completed sweep disappears after one render, but a matching close after the final notice can still update it.
  Releasing the skill's write lock ends its sweep even if the list returned fewer issues than its limit.
  Issue titles shown in the band are stripped of ANSI escapes, bidirectional overrides,
  control and zero-width characters and markup,
  and a progress file it accepts must be named `.magpie-issue-sweep-<id>.json` and stay inside the working directory.
  Runtimes without mods run the sweep unchanged.
- **The reassess progress band is additive.**
  Under Claude Code, `hooks/reassess-progress-band.ts`, registered from `duplicate-picker.ts` (#2800), keeps in-memory `issue-reassess` campaign progress.
  It updates on each Write of `<campaign>/<issue>/verdict.json` or a `summary.*` file and renders it above the prompt (`ui.render` on `AbovePrompt`) with no model turn.
  Text is stripped of ANSI escapes, bidirectional overrides, zero-width characters and control characters.
  Runtimes without mods run the campaign unchanged.

## Out of scope

- **Auto-closing or auto-labelling without confirmation.** No skill applies
  a tracker state change without an explicit maintainer confirmation step.
- **Continuous monitoring.** Each skill run is a triggered, bounded
  operation. Alerting and scheduled sweeps are CI / GitHub Actions
  responsibilities.
- **Cross-tracker deduplication.** `issue-deduplicate` operates within a
  single configured tracker. Resolving the same bug across two trackers
  (JIRA + GitHub Issues) requires a human-led merge.
- **Complex multi-file or architecture-level fixes.** `issue-fix-workflow`
  targets well-scoped, single-file bugs where a failing test + minimal
  patch is the right response. Large refactors or cross-cutting changes
  need a human-led workflow.
- **Security-class issues.** CVE-rated bugs and confidential reports flow
  through the `security-issue-*` family
  ([security-issue-lifecycle.md](security-issue-lifecycle.md)); the
  issue-management family handles the public general-issue tracker only.

## Acceptance criteria

1. Every issue-management skill is read-only or proposes-then-confirms;
   none applies a label, comment, close, or cross-link without maintainer
   confirmation.
2. `issue-stale-sweep` and `issue-deduplicate` require a second explicit
   confirmation before any issue is closed; a single confirmation posts
   the notice or cross-link only.
3. `issue-fix-workflow` hands back a branch + commit summary; a PR is
   opened only with `--draft-pr` and a confirmation, only as a draft through
   `gh pr create --web --draft`, and only after the pre-PR adversarial
   review block.
4. `issue-board-sync` sends no request before the maintainer confirms the
   plan of that board, and a second plan after applying it finds nothing more
   than the columns and lanes of what was just added.
5. `issue-backlog-stats` and `issue-reassess-stats` produce a rendered
   report without mutating any tracker state.
6. All family skills pass `skill-and-tool-validate` with no errors.

## Validation

```bash
uv run --project tools/skill-and-tool-validator --group dev skill-and-tool-validate
PYTHONPATH=tools/skill-evals/src magpie-python -m skill_evals.runner \
    tools/skill-evals/evals/issue-triage/ \
    tools/skill-evals/evals/issue-reassess/
```

Every skill in the family ships a behavioural eval suite under
`tools/skill-evals/evals/<skill>/`. Run `--cli` mode outside any sandbox that
denies the model CLI its credentials; an unauthenticated CLI now errors rather
than reporting a vacuous pass (see `meta-and-quality-tooling.md`).
#1434 fixed eleven issue-family cases that failed correct answers (ambiguous
output specs, fixtures that did not show what the expected answer claimed,
and keyword graders now replaced by judge checks); no safety check was
weakened.

## Known gaps

- **No adopter pilot has run the full family.** All eight skills are
  `experimental`; no maintainer has exercised the triage → reproduce →
  fix-draft → stale-sweep → deduplicate → dashboard pipeline end-to-end.
  Shape may change as pilot evaluations surface edge cases.
- **`issue-reproducer` resolves one runtime per reproducer, by
  language, but cannot detect a runtime the project did not configure.**
  It was never Python-only: the recipes cover JVM scripting languages,
  Gradle builds and Python through `runtime-invocation.md`. A project whose
  reproducers come in several languages lists them in that file's
  *Runtimes by language* table; a block whose language has no row is not
  run and never translated, and no runnable block is
  `cannot-run-environment`. Nothing infers a runtime the adopter did not
  name.
  <!-- gap-closes-when: none (narrative) -->
- **`issue-fix-workflow` is bounded to single-file, well-scoped bugs.**
  Multi-file refactors, cross-cutting API changes, and architecture-level
  fixes exceed the skill's scope and must be handed back to a human-led
  workflow. This boundary is intentional, not a tooling gap, but adopters
  should be aware of it.
- **`/magpie-backlog-stats` is not registered.**
  It has only a `command.run` handler: `duplicate-picker.ts` never passes it to `$.command.register` at session start, and it calls `$.proc.run` where the other mods use `$.process.run` (#2815).
  <!-- gap-closes-when: none (narrative) -->
