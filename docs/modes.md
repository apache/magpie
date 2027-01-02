<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Modes — MISSION taxonomy mapped to current skills](#modes--mission-taxonomy-mapped-to-current-skills)
  - [Status legend](#status-legend)
  - [Modes at a glance](#modes-at-a-glance)
  - [Triage](#triage)
  - [Mentoring](#mentoring)
  - [Drafting](#drafting)
  - [Pairing](#pairing)
  - [Agentic Autonomous](#agentic-autonomous)
  - [Meta](#meta)
  - [Mode lifecycle](#mode-lifecycle)
  - [Cross-references](#cross-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/legal/release-policy.html -->

# Modes — MISSION taxonomy mapped to current skills

[`MISSION.md`](../MISSION.md) frames the framework around five
toggleable **modes** of agent-assisted repository maintainership
and development: **Agentic Triage**, **Agentic Mentoring**, **Agentic Drafting**
(agent-authored fixes with human review), **Agentic Pairing**
(developer-side dev-cycle skills with mentorship intrinsic), and
**Agentic Autonomous** (limited fix-and-merge). Each adopting
project picks the modes that match its culture and risk
tolerance.

This document maps that taxonomy to the skills that currently
ship in the framework. It is the **honest snapshot** — modes
that are not yet implemented are listed as such, with a tracking
issue or roadmap pointer rather than a placeholder shell. Read
[`MISSION.md`](../MISSION.md) for the *why* of each mode and the
sequencing commitments behind them.

## Status legend

| Status | Meaning |
|---|---|
| **stable** | Implemented, in use by at least one adopter, behaviour expected to remain backward-compatible across minor framework versions. |
| **experimental** | Implemented but not yet covered by an adopter pilot or contributor-sentiment evaluation; shape may change. |
| **proposed** | Designed in [`MISSION.md`](../MISSION.md) but no skill yet exists; tracked for future implementation. |
| **off** | Deliberately not implemented per a MISSION-level sequencing rule (Agentic Autonomous). |

## Modes at a glance

The **Mode** column below holds the canonical identifier used in each skill's
`mode:` frontmatter (and validated against this table). The display name carried
in the docs and on the site prefixes it with *Agentic* — *Agentic Triage*,
*Agentic Mentoring*, *Agentic Drafting*, *Agentic Pairing*, and *Agentic
Autonomous* (the renamed former *Auto-merge*).

| Mode | Purpose | Status | Skill count |
|---|---|---|---|
| **Triage** | *(Agentic Triage)* Issues, security reports, PRs: spot, classify, route, surface duplicates. Every output is a suggestion the human signs off on. | stable (security) / experimental (pr-management, issue-management, contributor-nomination, repo-health, release-management) | 43 |
| **Mentoring** | *(Agentic Mentoring)* Joins issue and PR threads in a teaching register: clarifying questions, pointers to project conventions, paired examples from prior PRs, hand-off to a human when scope exceeds the agent. Also authors net-new good first issues, curates the existing backlog, explains filed issues to newcomers, and surfaces pull requests worth studying to lower onboarding latency. | experimental | 8 |
| **Drafting** | *(Agentic Drafting)* Agent drafts a fix for a well-scoped problem and opens a PR; every PR is reviewed and merged by a human committer. | stable (security-only); experimental (issue-management, audit-findings, repository hardening, release-management family, pr-management shepherd) | 15 |
| **Pairing** | *(Agentic Pairing)* Developer-side dev-cycle skills with mentorship intrinsic — multi-agent review pipelines, self-review and pre-flight patterns, scoped fix drafting under the developer's driver's seat. | experimental | 3 |
| **Meta** | *(framework infrastructure & authoring)* Adoption, isolation, upgrade, status, and skill-authoring flows plus read-only stats dashboards' framework plumbing. These skills are framework machinery rather than a maintainership mode; they do not act on issues, PRs, or contributor threads on their own. | stable | 25 |
| **Agentic Autonomous** | Autonomous analysis and merge proposals, restricted to objectively boring change classes only (lint, dependency bumps inside an allow-list, license-header insertion, formatting, broken-link repair); every merge is confirmed by a maintainer, possibly in a batch. | off | 0 |

Framework-infrastructure and authoring skills carry the **Meta**
mode — see [Meta](#meta) below.

## Triage

Inbound report and PR triage. The lowest-risk surface and the
foundation everything else builds on. Skills propose labels,
spot duplicates, link related discussions, classify reports
against prior triaged cases, and route to the right human; they
do not act without human review.

| Skill | Domain | Status |
|---|---|---|
| [`pr-management-triage`](../plugins/magpie-pr-management/skills/pr-triage/SKILL.md) | Generic PR queue triage. | experimental |
| [`pr-management-stats`](../plugins/magpie-pr-management/skills/stats/SKILL.md) | PR-queue reporting (supports triage decisions). | experimental |
| [`pr-management-code-review`](../plugins/magpie-pr-management/skills/code-review/SKILL.md) | Maintainer-facing deep code review. | experimental |
| [`pr-management-stack-review`](../plugins/magpie-pr-management/skills/stack-review/SKILL.md) | Stack-level review of a GitHub stacked pull request: chain currency, cross-layer file and seam checks, code by tier with a coverage table; one rolling `COMMENT`, never an approval. | experimental |
| [`reviewer-routing`](../plugins/magpie-pr-management/skills/reviewer-routing/SKILL.md) | Suggest a primary reviewer and optional backup for an open issue or PR from the configured roster, touched areas, git-history familiarity, and current review load; waits for maintainer confirmation before any assignment or review request. | experimental |
| [`issue-triage`](../plugins/magpie-issue/skills/triage/SKILL.md) | General-issue-tracker triage (per-issue classification + disposition proposal). | experimental |
| [`issue-reassess`](../plugins/magpie-issue/skills/reassess/SKILL.md) | Pool-level sweep of resolved / EOL issues for re-assessment. | experimental |
| [`issue-stale-sweep`](../plugins/magpie-issue/skills/stale-sweep/SKILL.md) | Sweep open issues for inactivity past a configurable threshold; proposes a nudge (`REQUEST-UPDATE`) or a pre-close notice (`CLOSE-STALE`); waits for maintainer confirmation before posting. | experimental |
| [`pr-stale-sweep`](../plugins/magpie-pr-management/skills/pr-stale-sweep/SKILL.md) | Sweep open PRs for inactivity past a configurable threshold; proposes a nudge (`REQUEST-UPDATE`) or a pre-close notice (`CLOSE-STALE`); skips maintainer-court and ready-labelled PRs; waits for maintainer confirmation before posting. | experimental |
| [`issue-backlog-stats`](../plugins/magpie-issue/skills/backlog-stats/SKILL.md) | Read-only maintainer dashboard for the open general-issue backlog: health rating, age/staleness breakdowns, area pressure ranking, and triage-funnel summary. | experimental |
| [`issue-board-sync`](../plugins/magpie-issue/skills/board-sync/SKILL.md) | Bring the project's GitHub Projects boards in line with its issues and pull requests: columns, swimlanes from labels, missing open items, archiving of closed ones; waits for maintainer confirmation of each board's plan. | experimental |
| [`issue-deduplicate`](../plugins/magpie-issue/skills/deduplicate/SKILL.md) | Merge two open `<issue-tracker>` issues that describe the same root cause, preserving both reporters' context; proposes closure comment on the duplicate and a cross-reference on the kept issue. | experimental |
| [`contributor-nomination`](../plugins/magpie-contributor-growth/skills/nomination/SKILL.md) | Nomination evidence brief for a named contributor — activity breadth, consistency, and factual evidence prose for a committer or PMC thread; never says whether they are ready. | experimental |
| [`contributor-calibrate`](../plugins/magpie-contributor-growth/skills/calibrate/SKILL.md) | Derives committer and PMC threshold floors from the project's past nomination decisions; proposes numbers-only config. | experimental |
| [`contributor-candidate-screen`](../plugins/magpie-contributor-growth/skills/candidate-screen/SKILL.md) | Surfaces likely committer and PMC candidates — deliberately more than the PMC would consider — as an alphabetical list with a short summary, in a verified-private repository; never a ranking or a verdict. | experimental |
| [`security-issue-import`](../plugins/magpie-security/skills/issue-import/SKILL.md) | Inbound security-report classification + initial routing. | stable |
| [`security-issue-import-from-pr`](../plugins/magpie-security/skills/issue-import-from-pr/SKILL.md) | Open a tracker from a security-relevant public PR. | stable |
| [`security-issue-import-from-md`](../plugins/magpie-security/skills/issue-import-from-md/SKILL.md) | Bulk-import findings from a markdown report. | stable |
| [`security-issue-deduplicate`](../plugins/magpie-security/skills/issue-deduplicate/SKILL.md) | Merge two trackers describing the same root-cause vulnerability. | stable |
| [`security-issue-invalidate`](../plugins/magpie-security/skills/issue-invalidate/SKILL.md) | Close a tracker as invalid with a polite-but-firm reporter reply. | stable |
| [`security-issue-sync`](../plugins/magpie-security/skills/issue-sync/SKILL.md) | Reconcile a tracker against its mail thread, fix PR, release train, and archives. | stable |
| [`security-cve-allocate`](../plugins/magpie-security/skills/cve-allocate/SKILL.md) | Allocate a CVE for a tracker (Vulnogram URL + paste-ready JSON). | stable |
| [`security-issue-triage`](../plugins/magpie-security/skills/issue-triage/SKILL.md) | Batch-triage open tracker issues carrying `needs triage`; classifies each into one of six dispositions and posts a proposal comment on confirmation. | experimental |
| [`security-model-verify`](../plugins/magpie-security/skills/model-verify/SKILL.md) | Pre-flight on a published security model, per repository: discoverability chain plus completeness against the minimum-bar rubric. Remediates with a repo PR or a private-list mail; never opens a public issue. | experimental |
| [`security-issue-import-via-forwarder`](../plugins/magpie-security/skills/issue-import-via-forwarder/SKILL.md) | Sub-skill of `security-issue-import` / `-invalidate` / `-sync` for the relay/forwarder case: reports relayed by an upstream broker (e.g. ASF security team) rather than arriving directly from the reporter. | experimental |
| [`security-issue-import-from-scan`](../plugins/magpie-security/skills/issue-import-from-scan/SKILL.md) | Triage a security scanner's multi-finding output (via the `scan-format` adapter) into per-finding dispositions; opens tracker issues only after operator confirmation of the triage decisions. | experimental |
| [`contributor-identity-map`](../plugins/magpie-contributor-growth/skills/identity-map/SKILL.md) | Maps a contributor's GitHub handle to their Slack, Discord, Matrix, mailing-list, and social-media handles; grades the evidence and records only the mappings a maintainer confirms. | experimental |
| [`contributor-activity-sweep`](../plugins/magpie-contributor-growth/skills/activity-sweep/SKILL.md) | Read-only GitHub activity card for a named contributor: PR authorship, code-review participation, issues, and comments over a configurable window. | experimental |
| [`contributor-sentiment`](../plugins/magpie-contributor-growth/skills/sentiment/SKILL.md) | Measures contributor-sentiment signals (thread tone, time-to-first-reply, first-PR retention, reviewer load) and produces the structured gate report for experimental→stable advancement. | experimental |
| [`pr-management-merge-candidates`](../plugins/magpie-pr-management/skills/merge-candidates/SKILL.md) | Identify trivial, low-risk PRs in the `ready for maintainer review` queue that pass every quality gate and touch only supplementary areas (docs, changelog, translations, tests); surfaces candidates with diff summaries and the exact merge command. | experimental |
| [`ci-runner-audit`](../plugins/magpie-repo-health/skills/ci-runner-audit/SKILL.md) | Read-only audit of GitHub Actions workflow runner compatibility across one repo, an explicit set, one Apache project's repos, or the full Apache GitHub org. | experimental |
| [`dependency-vulnerability-audit`](../plugins/magpie-repo-health/skills/dependency-vulnerability-audit/SKILL.md) | Read-only dependency vulnerability audit: detects the project's dependency manager(s), runs the appropriate audit tool, surfaces patchable findings grouped by severity, and proposes upgrades for maintainer review. | experimental |
| [`dependency-license-audit`](../plugins/magpie-repo-health/skills/dependency-license-audit/SKILL.md) | Read-only license audit of the dependency tree: resolves each dependency's declared license, classifies against the ASF three-category model (A/B/X) or a custom allowlist, and reports forbidden, binary-only (category B), and unknown-license dependencies. | experimental |
| [`workflow-security-audit`](../plugins/magpie-repo-health/skills/workflow-security-audit/SKILL.md) | Read-only GitHub Actions workflow security audit powered by `zizmor`: surfaces injection vulnerabilities, excessive permissions, unpinned external actions, and self-hosted-runner fork-secret leaks. | experimental |
| [`workflow-optimization`](../plugins/magpie-repo-health/skills/workflow-optimization/SKILL.md) | Read-only review of one repository's GitHub Actions workflows and run history against the ASF Infra workflow-optimization practices; produces a prioritised plan to cut runner use. | experimental |
| [`license-compliance-audit`](../plugins/magpie-repo-health/skills/license-compliance-audit/SKILL.md) | Read-only license-compliance audit: LICENSE presence, NOTICE completeness when required, and SPDX-header consistency across source files; proposes remedies for maintainer review. | experimental |
| [`flaky-test-triage`](../plugins/magpie-repo-health/skills/flaky-test-triage/SKILL.md) | Read-only flaky-test detection from CI run history: per-job failure-rate analysis over a configurable window, separating intermittent (flaky) from deterministic failures. | experimental |
| [`repo-hardening-audit`](../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md) | Read-only audit of how a GitHub repository is set up against the repository-hardening catalogue, covering file, GitHub API, workflow and cloud checks, opt-outs, a prioritised summary and recorded state; picks the management profile on every run (`asf` only from `organization: ASF`, otherwise the GitHub API admin check) and checks the measures that apply to it. | experimental |
| [`repo-hardening-guide`](../plugins/magpie-repo-health/skills/hardening-guide/SKILL.md) | Guided, resumable path through repository hardening: asks how much explanation the maintainer wants, confirms the project type and target level, plans the audit's open measures by priority, and walks them one at a time, handing the chosen ones to `repo-hardening-apply`; can be paused at any question and resumed from the state file. | experimental |
| [`release-verify-rc`](../plugins/magpie-release-management/skills/verify-rc/SKILL.md) | Read-only pre-flight on a staged RC: signatures against project KEYS, checksums, license headers (Apache RAT), NOTICE/LICENSE diff, no prohibited binaries, version-string consistency. Doubles as an Agentic Pairing-mode skill voters run in their own dev loop. | experimental |
| [`release-vote-tally`](../plugins/magpie-release-management/skills/vote-tally/SKILL.md) | Fetch the approval signal for an RC, classify each reply (+1 / 0 / -1) binding vs non-binding against the configured roster, produce the tally summary, and draft the `[RESULT] [VOTE]` email. Conservative on ambiguous votes, refuses to count. | experimental |
| [`release-archive-sweep`](../plugins/magpie-release-management/skills/archive-sweep/SKILL.md) | Scan `dist/release/<project>/`, identify releases past retention, propose the `svn mv` sequence to `archive.apache.org`. | experimental |
| [`release-audit-report`](../plugins/magpie-release-management/skills/audit-report/SKILL.md) | Per-release structured report (RM, voters with binding flags, artefacts with sigs and checksums, promote revision, `[ANNOUNCE]` archive URL) appended to the project's audit log. | experimental |

Three notes on the boundaries:

- `pr-management-code-review` is a deeper variant of triage —
  the agent reads diff and surrounding code rather than only
  metadata, but the output is still a suggestion for the human
  reviewer. It belongs to Agentic Triage by the same rule.
- `security-cve-allocate` is procedural rather than classificatory
  (CVE allocation happens after assessment), but it shares Agentic Triage's
  shape: the agent prepares a paste-ready artefact, the human
  PMC member submits it. Listed here for navigability.
- The four `release-*` Agentic Triage skills share the same paste-ready-
  artefact shape: `release-verify-rc` reports pass/fail per check,
  `release-vote-tally` proposes `[RESULT]`, `release-archive-sweep`
  proposes an `svn mv` sequence, `release-audit-report` proposes
  an audit-log append. None of them flip state labels or
  publish artefacts, see
  [`tools/spec-loop/specs/release-management-skills.md` § Cross-cutting commitments](../tools/spec-loop/specs/release-management-skills.md#cross-cutting-commitments).

## Mentoring

**Status: experimental. 8 skills shipped.**

[`MISSION.md` § Agentic Mentoring](../MISSION.md#technical-scope) names this
the highest-value project-side mode and the one off-the-shelf agent
tooling skips. The spec — tone guide, hand-off protocol, adopter
contract — landed ahead of the skill code so the project's tone
choices were reviewable independently from the runtime behaviour.

| Skill | Purpose | Status |
|---|---|---|
| [`pr-management-thread-mentor`](../plugins/magpie-pr-management/skills/thread-mentor/SKILL.md) | Draft a teaching-register comment on a single GitHub issue or PR thread; waits for maintainer confirmation before posting. | experimental |
| [`good-first-issue-author`](../plugins/magpie-mentoring/skills/good-first-issue-author/SKILL.md) | Draft one net-new good first issue from a supplied gap or small task (suitability gate + readiness checklist); waits for maintainer confirmation before filing. | experimental |
| [`mentoring-welcome`](../plugins/magpie-mentoring/skills/welcome/SKILL.md) | Draft a first-contact orientation comment for a first-time contributor on a newly opened issue or PR; checks the author's first visible issue or PR for `NONE`, drafts a welcome with contributing-guide link and expected next steps; waits for maintainer confirmation before posting. | experimental |
| [`contributor-to-committer`](../plugins/magpie-contributor-growth/skills/contributor-to-committer/SKILL.md) | Read-only brief showing a contributor's GitHub activity next to the adopter's committer/PMC reference levels as plain numbers with the difference; surfaces information only — no ranking, status, or readiness verdict, the PMC decides. | experimental |
| [`good-first-issue-sweep`](../plugins/magpie-mentoring/skills/good-first-issue-sweep/SKILL.md) | Sweep the open issue backlog for existing issues that could be labelled as good first issues; scores each against the G1–G7 suitability rubric and classifies as READY / NEAR-MISS / SKIP; proposes labels only after explicit maintainer confirmation. | experimental |
| [`onboarding-concierge`](../plugins/magpie-contributor-growth/skills/onboarding-concierge/SKILL.md) | Answer a newcomer's "how do I contribute here" question by grounding the response in `CONTRIBUTING.md` and the project's own docs; classifies the question (setup / workflow / first-issue), retrieves the relevant excerpt, and drafts a concise answer; hands off to a human for design, security, or out-of-scope questions. | experimental |
| [`newcomer-issue-explainer`](../plugins/magpie-mentoring/skills/newcomer-issue-explainer/SKILL.md) | Given an open good-first-issue, explain it in beginner terms and sketch a concrete approach (file pointers, done-definition, where to ask); assessment gate declines closed, security-sensitive, or scope-unclear issues; nothing is posted without maintainer confirmation. | experimental |
| [`newcomer-pr-discovery`](../plugins/magpie-mentoring/skills/newcomer-pr-discovery/SKILL.md) | Discover merged or open pull requests worth studying for new contributors on `<upstream>`; returns a ranked, annotated list with learning value, relevant code areas, links, and explicit evidence-limitation notes; read-only, never reviews or modifies PRs, and treats open PRs as study-only. | experimental |

| Doc | Purpose |
|---|---|
| [`docs/mentoring/README.md`](mentoring/README.md) | Family overview, current status, planned shape. |
| [`tools/spec-loop/specs/mentoring-mode.md`](../tools/spec-loop/specs/mentoring-mode.md) | Full spec: scope, triggers, register, hand-off, adopter knobs. |
| [`projects/_template/mentoring-config.md`](../plugins/magpie-setup/templates/mentoring-config.md) | Adopter-config scaffold (required before running the skill). |

The prototype ships flagged `mode: Mentoring` + `experimental`. Shape
may change as adopter pilots and contributor-sentiment evaluation land.
The skill is read-only by default and never posts without explicit
maintainer confirmation — see
[`pr-management-thread-mentor/SKILL.md`](../plugins/magpie-pr-management/skills/thread-mentor/SKILL.md)
for the full contract.

The closest existing surface is
[`pr-management triage render`](../tools/pr-management/README.md#triage-render--the-contributor-facing-bodies),
which carries Agentic Triage classification responses — informational,
not pedagogical. It is **not** Agentic Mentoring.

## Drafting

The agent drafts a fix for a well-scoped problem (a tracked
issue, a triaged security report with team consensus on scope, a
failing test with an obvious cause, a documentation hole) and
opens a PR. Every PR is reviewed and merged by a human committer;
the agent never merges its own work.

| Skill | Domain | Status |
|---|---|---|
| [`security-issue-fix`](../plugins/magpie-security/skills/issue-fix/SKILL.md) | Draft a fix PR in `<upstream>` from a triaged, CVE-allocated tracker. | stable (security-only) |
| [`issue-fix-workflow`](../plugins/magpie-issue/skills/fix-workflow/SKILL.md) | Draft a fix for a triaged general-issue-tracker issue (BUG or FEATURE-REQUEST). | experimental |
| [`security-submit-to-oss-scan`](../plugins/magpie-security/skills/submit-to-oss-scan/SKILL.md) | Draft the enrolment PR for an automated security scanner: `project.yaml`, an offline-capable `Dockerfile`, and a threat-model summary derived from the project's security model. | experimental |
| [`audit-finding-fix`](../plugins/magpie-repo-health/skills/audit-finding-fix/SKILL.md) | Draft fixes for non-security audit-tool findings (lint violations, type errors, CodeQL alerts, doc-coverage gaps); re-runs the tool after each batch to confirm findings are cleared. | experimental |
| [`repo-hardening-apply`](../plugins/magpie-repo-health/skills/hardening-apply/SKILL.md) | Turn the GAP measures of a repository-hardening audit into confirmed changes: file edits (workflows, `dependabot.yml`, `CODEOWNERS`, `SECURITY.md`, and `.asf.yaml` under `asf`) as one local commit and a PR draft, repository settings as vetted writes (`self-admin`) or drafted INFRA tickets and admin requests, and cloud changes as Terraform or OpenTofu access and workload drafts with an apply order that Magpie never plans or applies. | experimental |
| [`pr-management-shepherd`](../plugins/magpie-pr-management/skills/shepherd/SKILL.md) | Get the maintainer's own open PRs to mergeable: re-run timed-out CI, fix failures and code-scanning notes, rebase, repair a red default branch; routes others' PRs to review. Agent never merges. | experimental |
| [`release-backport-sync`](../plugins/magpie-release-management/skills/backport-sync/SKILL.md) | One sync PR that brings a milestone's merged PRs to its `vX-Y-test` branch, one `-x` pick each, landed by a CI-gated fast-forward. | experimental |
| [`release-prepare`](../plugins/magpie-release-management/skills/prepare/SKILL.md) | Planning issue + version-bump / changelog / NOTICE / LICENSE prep PR (Steps 1-2). Also the post-release `-SNAPSHOT` bump (Step 14). | experimental |
| [`release-keys-sync`](../plugins/magpie-release-management/skills/keys-sync/SKILL.md) | Draft the `KEYS` diff for a new Release Manager (Step 3). Agent never holds the private key. | experimental |
| [`release-rc-cut`](../plugins/magpie-release-management/skills/rc-cut/SKILL.md) | Paste-ready command sequence: signed tag, build, detached signatures, checksums, `svn import` to `dist/dev/` (Steps 4-5). Agent never signs and never imports. | experimental |
| [`release-vote-draft`](../plugins/magpie-release-management/skills/vote-draft/SKILL.md) | Draft the `[VOTE]` email body to `dev@<project>` (Step 7). Agent never sends. | experimental |
| [`release-promote`](../plugins/magpie-release-management/skills/promote/SKILL.md) | Emit the backend-shaped promotion command set for a release that has passed its vote; proposes the `promoted` label. Agent never runs the promotion command and never publishes the release. | experimental |
| [`release-announce-draft`](../plugins/magpie-release-management/skills/announce-draft/SKILL.md) | Draft the `[ANNOUNCE]` email body for `announce@apache.org` and the site-bump PR (Step 11). Agent never sends mail and never merges the PR. | experimental |
| [`security-model-prepare`](../plugins/magpie-security/skills/model-prepare/SKILL.md) | Draft a project's first security model in draft-first mode and land it, with its `AGENTS.md` → `SECURITY.md` discoverability chain, as one reviewable PR per repository. Maintainers ratify; the agent never merges. | experimental |
| [`security-model-update`](../plugins/magpie-security/skills/model-update/SKILL.md) | Draft the model diff implied by the decision history — new known-non-finding entries and a model-gap list — regression-checked so a widened disclaimer cannot start closing real vulnerabilities. Read-only on the tracker. | experimental |

[`audit-finding-fix`](../plugins/magpie-repo-health/skills/audit-finding-fix/SKILL.md)
extends Agentic Drafting to **non-security audit-tool findings**: lint
violations, type errors, CodeQL alerts, and documentation-coverage
gaps. It is the generic-Agentic Drafting companion to
[`issue-fix-workflow`](../plugins/magpie-issue/skills/fix-workflow/SKILL.md)
(issue-tracker bugs) and
[`security-issue-fix`](../plugins/magpie-security/skills/issue-fix/SKILL.md)
(security-class findings). Failing tests with an obvious cause
remain proposed.

The `release-*` skills form a single family
([`docs/release-management/README.md`](release-management/README.md))
spanning Agentic Drafting (Steps 1–5, 7, 10–11, 14) and Agentic Triage (Steps 6, 9,
12–13). All ten have now shipped `experimental`. They share the
security family's discipline that every state-changing action is a
*proposal* the human executes — see
[`tools/spec-loop/specs/release-management-skills.md` § Cross-cutting commitments](../tools/spec-loop/specs/release-management-skills.md#cross-cutting-commitments).

For security-class Agentic Drafting PRs, the public surface strips CVE
and private context per the project's disclosure policy, so the
public surface stays clean until the embargo lifts — see
[`AGENTS.md` § Confidentiality](../AGENTS.md#confidentiality-of-the-tracker-repository)
for the rules the skill enforces.

## Pairing

**Status: experimental. 3 skills.**

[`MISSION.md` § Agentic Pairing](../MISSION.md#technical-scope) introduces
this mode as the developer-side counterpart to the project-side
modes. Where Agentic Triage / Agentic Mentoring / Agentic Drafting / Agentic Autonomous describe
the agent's presence on the project's own infrastructure, Agentic Pairing
skills run in the maintainer's or contributor's *own* dev loop —
multi-agent review pipelines, self-review and pre-flight patterns,
scoped fix drafting under the developer's driver's seat.
**Mentorship is intrinsic** to Agentic Pairing skills: the agent handles
the mechanical, implementation-detail review (formatting,
conventions, lint-grade nits) so the human conversation between
contributor and maintainer — and between peer maintainers —
stays on design, reasoning, and the trade-offs the project cares
about. Agentic Pairing skills are the platform's mechanism for protecting
the **ASF contribution path** (contributor → committer → PMC)
against being eroded by automation that replaces, rather than
augments, the human-to-human relationships that path is built on.

Agentic Pairing skills don't make state changes on behalf of the project;
they share the same skill format and security posture as the
project-side modes, so a maintainer who already trusts the
framework for Agentic Triage gets the same posture for the patches they
write themselves.

| Skill | Domain | Status |
|---|---|---|
| [`pairing-self-review`](../plugins/magpie-pairing/skills/self-review/SKILL.md) | Pre-flight self-review of local changes before opening a PR. Read-only; returns a structured report. | experimental |
| [`pairing-multi-agent-review`](../plugins/magpie-pairing/skills/multi-agent-review/SKILL.md) | Fan a diff through three independent review passes (correctness, security, conventions) and merge findings. | experimental |
| [`pre-first-pr-check`](../plugins/magpie-pr-management/skills/pre-first-pr-check/SKILL.md) | Newcomer-facing pre-flight checklist: SPDX headers, commit-message shape, Generated-by trailer, placeholder convention. Read-only. | experimental |

**Sequencing.** Agentic Pairing ships before Agentic Autonomous in the project's
automation roadmap — batched, maintainer-confirmed merges of agent-prepared changes
follows only after Agentic Pairing has established that human reasoning
and relationships, not implementation chatter, are the
load-bearing parts of the workflow.

| Doc | Purpose |
|---|---|
| [`docs/pairing/README.md`](pairing/README.md) | Family overview: skills, when to use each, adopter contract. |

## Agentic Autonomous

**Status: off. Deliberately not implemented.**

[`MISSION.md` § Agentic Autonomous](../MISSION.md#technical-scope) holds
the mode off until Agentic Triage, Agentic Mentoring, Agentic Drafting, and Agentic Pairing
have been running for two quarters and contributor-sentiment
data says the project is healthier, not just faster.
Security-class changes are explicitly **out** of Agentic Autonomous:
it never touches anything embargoed or CVE-tagged.

Autonomous here means the analysis and the proposal, not the decision:
the agent finds, prepares, checks and proposes the merges, and a maintainer
confirms every one of them, possibly as one batch of similar changes
reviewed and approved together
([RFC-AI-0004, Principle 1](rfcs/RFC-AI-0004.md#agentic-autonomous-autonomous-analysis-confirmed-merges)).

[`.asf.yaml`](../.asf.yaml) sets `pull_requests.allow_auto_merge: true`.
That is GitHub's auto-merge: once a maintainer has decided to merge a pull request,
GitHub merges it when its checks pass.
It only times a merge the maintainer decided, and has nothing to do with Agentic Autonomous.

When Agentic Autonomous ships, the eligible change classes will be
declared per-adopter in `<project-config>/` and gated by an
allow-list that the framework refuses to grow without an
adopter PR.

## Meta

The **Meta** mode (`mode: Meta`) covers skills that are framework
machinery rather than a maintainership mode: adoption, isolation,
upgrade, status, and skill-authoring flows, plus read-only stats
dashboards and evidence producers. They support the framework and
the maintainer's own tooling; they do not act on issues, PRs, or
contributor threads on their own. The always-on `setup` and
`utilities` families live entirely in this mode.

| Skill | Purpose |
|---|---|
| [`setup`](../plugins/magpie-setup/skills/setup/SKILL.md) | Adopt the framework into an adopter repo; manage the snapshot, symlinks, and overrides. |
| [`setup-upstream-fix`](../plugins/magpie-setup/skills/upstream-fix/SKILL.md) | Turn a framework bug hit while running a skill into a fix PR against `apache/magpie`. |
| [`skill-reconciler`](../plugins/magpie-utilities/skills/skill-reconciler/SKILL.md) | Compare two near-duplicate skills and classify each difference as ALLOWED / DRIFT / SAFETY-BASELINE. Read-only. |
| [`issue-reproducer`](../plugins/magpie-issue/skills/reproducer/SKILL.md) | Per-issue code extraction + execution; produces structured evidence. Read-only on the tracker. |
| [`issue-reassess-stats`](../plugins/magpie-issue/skills/reassess-stats/SKILL.md) | Read-only dashboard over reassessment-campaign verdict.json files. |
| [`setup-isolated-setup-install`](../plugins/magpie-setup/skills/isolated-setup-install/SKILL.md) | Install the credential-isolation sandbox harness. |
| [`setup-isolated-setup-update`](../plugins/magpie-setup/skills/isolated-setup-update/SKILL.md) | Update pinned system tools (`bubblewrap`, `socat`, agent CLI) past the cooldown window. |
| [`setup-isolated-setup-verify`](../plugins/magpie-setup/skills/isolated-setup-verify/SKILL.md) | Read-only health check of the sandbox harness. |
| [`setup-override-upstream`](../plugins/magpie-setup/skills/override-upstream/SKILL.md) | Promote an adopter's local override into a framework PR. |
| [`setup-shared-config-sync`](../plugins/magpie-setup/skills/shared-config-sync/SKILL.md) | Sync shared configuration across worktrees. |
| [`setup-isolated-setup-doctor`](../plugins/magpie-setup/skills/isolated-setup-doctor/SKILL.md) | In-session functional health check of the secure-agent sandbox: probes SSH agent / Yubikey reachability, localhost port access, and filesystem restrictions. |
| [`setup-detect-harness`](../plugins/magpie-setup/skills/detect-harness/SKILL.md) | Identify the active harness from local session markers. |
| [`setup-status`](../plugins/magpie-setup/skills/status/SKILL.md) | Render a Markdown adoption dashboard: install method and pin, drift, and which skills are wired in the current repo. |
| [`setup-welcome-guide`](../plugins/magpie-setup/skills/welcome-guide/SKILL.md) | Show a Magpie welcome guide on demand — the general one or a family's — and turn a dismissed one back on. |
| [`setup-upgrade`](../plugins/magpie-setup/skills/upgrade/SKILL.md) | Upgrade Magpie in one run ("upgrade magpie"): move to the new version with `setup update` when needed, check this machine and project, apply one approved plan, re-check, and print exact commands for what is out of reach. |
| [`setup-privacy-llm`](../plugins/magpie-setup/skills/privacy-llm/SKILL.md) | Decide which LLMs may see this project's private foundation content, write `privacy-llm.md`, and prove it with the approved-model gate and the PII redactor. |
| [`committer-onboarding`](../plugins/magpie-contributor-growth/skills/committer-onboarding/SKILL.md) | Post-vote committer and PMC onboarding for Apache projects: walks the nominator through every step from ICLA check to welcome announcement for both podlings and TLPs. |
| [`security-tracker-stats-dashboard`](../plugins/magpie-security/skills/tracker-stats-dashboard/SKILL.md) | Generate a self-contained HTML dashboard of `<tracker>` statistics (lifecycle-band breakdowns, time-to-triage trends, velocity) without modifying any tracker state. |
| [`optimize-skill`](../plugins/magpie-utilities/skills/optimize-skill/SKILL.md) | Optimize an existing framework skill by applying restructuring patterns: split oversized SKILL.md into linked sibling docs, trim frontmatter, improve eval alignment. |
| [`optimize-agents-md`](../plugins/magpie-utilities/skills/optimize-agents-md/SKILL.md) | Make an agent-instruction file (`AGENTS.md`, `CLAUDE.md`) cheaper to load without losing a rule: measure its always-on cost, propose passes, and prove every normative sentence survived. |
| [`prepare-for-agents`](../plugins/magpie-utilities/skills/prepare-for-agents/SKILL.md) | Walk a maintainer through preparing a repository for agentic contributions, or re-checking one: Magpie adoption, skill families, `AGENTS.md`, project skills, harness wiring and contributor docs, each phase handed to the skill that owns it. |
| [`pre-release-sweep`](../plugins/magpie-utilities/skills/pre-release-sweep/SKILL.md) | Before a release, check specs, docs, principles, shipped tools and evals against the code and find issues already resolved; one small PR per finding. |
| [`list-skills`](../plugins/magpie-utilities/skills/list-skills/SKILL.md) | Print a live index of every skill in this repository grouped by family, with each skill's name and first-sentence description. |
| [`write-skill`](../plugins/magpie-utilities/skills/write-skill/SKILL.md) | Author a new framework skill or update an existing one: frontmatter, placeholder convention, injection defences, Privacy-LLM gate-check, and validator sign-off. |
| [`report-framework-issue`](../plugins/magpie-utilities/skills/report-framework-issue/SKILL.md) | File a redacted bug / change-proposal issue against `apache/magpie` when a skill or tool misbehaves; the mandatory public-disclosure scrub keeps private tracker / CVE / cross-project content out. The report-an-issue sibling of `setup-upstream-fix` (which opens a fix PR). |

The `setup*` skills ship as the always-on **setup family** — see
[`docs/setup/README.md`](setup/README.md) — and `list-skills`,
`optimize-skill`, `optimize-agents-md`, `prepare-for-agents`, `write-skill`, `report-framework-issue`, and `skill-reconciler` as the
always-on **utilities family**. The rest (`committer-onboarding`,
`security-tracker-stats-dashboard`, `issue-reproducer`,
`issue-reassess-stats`) are opt-in family skills that nonetheless
carry the Meta mode because they are read-only dashboards or
evidence producers, not maintainership actions.

## Mode lifecycle

A mode moves through four states as it matures:

1. **proposed** — designed in [`MISSION.md`](../MISSION.md), no
   skill code yet. Spec PRs may land before any skill code so
   tone, scope, and adopter knobs are reviewable in isolation.
2. **experimental** — at least one skill exists, behaviour may
   change, no adopter pilot has run an evaluation. Adopters
   can opt-in but should expect breaking changes between
   framework versions.
3. **stable** — at least one adopter is running the mode in
   production, behaviour is backward-compatible across minor
   framework versions. The default state for skills shipped to
   adopters.
4. **graduated-to-Agentic-Autonomous-eligible** *(future state; Agentic Triage,
   Agentic Mentoring, Agentic Drafting, and Agentic Pairing only)* — the mode has run
   stable for two quarters with positive contributor-sentiment
   evidence, the framework will start considering an equivalent
   change class for Agentic Autonomous. This state does not exist yet
   because Agentic Autonomous itself is off.

A mode can be **retracted** from any state. The retraction
triggers MISSION names — sustained negative contributor
sentiment, a confidentiality leak, a sandbox bypass that escapes
detection — apply per-adopter and per-mode. A retraction in one
adopter does not auto-retract in another, but the framework
records it for cross-adopter pattern detection.

## Cross-references

- [`MISSION.md`](../MISSION.md) — the *why* of each mode, the
  sequencing commitments, and the privacy/security/vendor-
  neutrality posture each mode inherits.
- [`README.md`](../README.md#skill-families) — adopter-facing
  skill family table; this document is the maintainer-facing
  taxonomy view of the same skills.
- [`AGENTS.md`](../AGENTS.md) — repository-level rules every
  mode inherits (external content as data, polite-but-firm
  tone, brevity, confidentiality).
- [`docs/mode-economics.md`](mode-economics.md) — indicative token-cost
  shape per mode and model class; for maintainers evaluating adoption.
