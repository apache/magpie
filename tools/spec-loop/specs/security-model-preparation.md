<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Security-model preparation (produce, verify, update)
status: experimental
kind: feature
mode: Drafting
source: >
  docs/security/security-model-preparation.md. The three
  security-model-* skills and security-submit-to-oss-scan. The external rubric at
  https://github.com/alpha-omega-security/threat-model. Transplanted and
  generalised from the ASF security team's own model-preparation
  workflow.
acceptance:
  - A project with no model can reach a published, discoverable one via
    prepare → verify, with maintainer consent before the first repo write.
  - Discoverability is the only hard gate; completeness gaps are proposals.
  - The update loop never produces a model that closes a report the
    project historically fixed.
---

# Security-model preparation

## What it does

Gets a project's security model **written**, **findable**, and **current**
— the document the security-issue lifecycle routes findings against. Three
skills: produce a first model in draft-first mode and land it; pre-flight
an existing one for discoverability and completeness; and read the accrued
triage decisions back into it.
A fourth, `security-submit-to-oss-scan`, carries the model to an automated
scanner as a derived summary and keeps that copy in step with it.

Who prepares and maintains a model is the project's choice, through the
security-model contract (`tools/security-model/`, `security_model.implementation`:
`built-in` by default, or `alpha-omega`). The default rubric for *what a model
contains* is maintained externally by Alpha-Omega and referenced by URL. The framework keeps no local copy — a
second copy of a specification is a second specification. What the
framework owns is everything around it: consent, the discoverability
chain, PR mechanics, confidentiality scrubbing, and the feedback loop from
triage history back into the document.

## Where it lives

- Contract: `tools/security-model/` (`contract:security-model`), with two implementations:
  `tools/security-model-built-in/`, where the Magpie skills do the work themselves following the rubric by URL,
  and `tools/security-model-alpha-omega/`, backed by the Alpha-Omega threat-model plugin, which runs only under Claude Code.
  An action the chosen implementation does not provide falls back to `built-in`.
- Skills: `security-model-prepare` (Drafting), `security-model-verify`
  (Triage), `security-model-update` (Drafting), at
  `plugins/magpie-security/skills/model-{prepare,verify,update}/SKILL.md`
  behind `skills/security-model-*` symlinks.
  `security-model-verify` keeps its orchestration in `SKILL.md` and its
  helper usage and PR/mail templates in the linked siblings `helper.md`
  and `templates.md` (#1436).
- Helper: `plugins/magpie-security/skills/model-verify/scripts/model_pr.py`
  — the create-or-append `AGENTS.md` / `SECURITY.md` scaffold plus the PR
  mechanics, with the pure file-merge core unit-tested in
  `plugins/magpie-security/skills/model-verify/tests/`.
  Since #2152 it refuses a `--model-name` that is not a relative path inside
  the clone (absolute, `..`, or resolving outside it), a `--repo` that is not
  `<owner>/<name>`, and a missing `--model` or `--body-file`, all before
  cloning; it refuses to reuse an existing clone under `--workdir` without
  `--overwrite`, and in `--dry-run` creates no fork and falls back to a
  `<fork-owner>` placeholder when `gh api user` fails.
  The skills run it through the `magpie-python` launcher from its
  `<framework>` copy (`magpie-python
  <framework>/plugins/magpie-security/skills/model-verify/scripts/model_pr.py`),
  never from the skill's own directory, which on a marketplace install sits
  in the plugin cache the sandbox cannot read (#2477, #2522).
- Deep doc: `docs/security/security-model-preparation.md`.
- Adopter config: `<project-config>/security-model.md` § *Model
  preparation, verification, and update*; the scaffold ships at
  `plugins/magpie-setup/templates/security-model.md` (#1410).
  All three skills declare `security-model.md` in `requires_config:`
  (verify also `project.md`), so the generated pre-flight stops a run
  that lacks it (model-update gained its declaration in #1444).
- Threat model: skill family F in `docs/security/threat-model.md`
  *Appendix B — Security skill family STRIDE model* (F.1–F.7,
  mitigations M.30–M.36); since #1859 the document's main body is the
  project-wide model on the Alpha-Omega rubric (§1.1–§1.19), and
  Magpie's own `SECURITY.md` points at it.
- Scanner copy (#1786): `security-submit-to-oss-scan` (Drafting,
  `plugins/magpie-security/skills/submit-to-oss-scan/SKILL.md`, file
  contracts in `references/enrolment-files.md`) prepares the `enrol` or
  `update` PR against `anthropics/oss-scanner`: `project.yaml`, an
  offline-capable `Dockerfile`, and a `threat_model.md` derived from this
  model.
  `security-model-prepare` points at it, and `security-model-update`
  Step 12 proposes a refresh, one PR per copy, for every row of the
  template's *Scanner threat-model summaries* table
  (`<project-config>/security-model.md`) whose *derived from* model commit
  is not the model file's latest.
  Its `<upstream>` PR is committed, pushed and opened through the vetted git
  operations (`vetted-git-publish`, `--caller security-submit-to-oss-scan`),
  with `gh pr create --web` as the fallback; the `<scanner-repo>` commands
  stay with the maintainer, outside the policy (#2228).
  When `pr-add-label` exits `5` because `[values] upstream_labels` does not
  list the label, the skill follows its generated `unlisted-value-ask.md`
  block: it stops that one write, checks the label exists with the
  `upstream-label-list` read, and asks the user once to add the value to the
  policy (a diff the user applies and re-approves) or skip it; it never
  writes the policy itself or retries with another value (#2428, #2491).
  Eval suite: `tools/skill-evals/evals/security-submit-to-oss-scan/`
  (Step 5 derivation, 2 cases).

## Behaviour & contract

- **Consent before the first repository write.** An unsolicited PR against
  a project that never asked costs a maintainer a review cycle they did
  not budget. The conversation goes to the private governance list first.
- **Discoverability (`AGENTS.md` → `SECURITY.md` → model) is the only hard
  gate.** A model an agent cannot reach is an absent one. Completeness is
  graded: every gap is a proposal the maintainer decides on, never a
  precondition.
  On GitHub, `security-model-verify` fetches the first two hops
  (`AGENTS.md` and `SECURITY.md` at the pinned ref) for every repository in
  one aliased GraphQL query, run as a plain `gh api graphql` from a scratch
  query file, instead of two contents reads per repository (#1443).
- **Mechanical gap → PR; substantive gap → private mail; never a public
  issue.** A public list of a project's threat-model gaps is an inventory
  a hostile researcher would mine, many projects have no usable public
  tracker, and maintainers who read mail may never see a tracker
  notification.
- **Provenance on every non-trivial claim** (documented / maintainer /
  assumption / inferred). An inferred claim resolves to a numbered open
  question and never licenses a closing disposition — that is what makes a
  draft written by a non-maintainer safe to publish in the project's
  voice.
- **The asymmetry governs every judgement call.** Wrongly escalating a
  non-finding wastes an afternoon; wrongly closing a real vulnerability
  answers a live issue with "not a bug". Narrow a claim to resolve a
  conflict; never widen one.
- **Known non-findings are fenced.** Only a recurring
  `BY-DESIGN: property-disclaimed` close feeds the section; no
  `OUT-OF-MODEL:*` route is ever promoted (it sits below the section in
  the precedence order, so promoting it lifts it above the checks that
  decided it); report quality is never a match condition; two independent
  occurrences minimum.
- **Private in, public out.** The update loop's input is the tracker and
  its output is a public document, so it scrubs before *display*, not
  before send.
- **No programme, vendor, or engagement identity on a public surface** —
  PR titles, bodies, commit messages, branch names.
- **Adversarial review of the model PR.** `security-model-prepare` and
  `security-model-verify` carry the shared pre-PR adversarial-review
  block and review the helper's `--dry-run` diff with the PR title and
  body as they will be posted (#1372).
  As security-family skills they run it whenever at least one reviewer
  is configured, whatever the `mode`; findings are advisory and never
  block the flow.
- **The scanner's threat model is derived, never authored.**
  `security-submit-to-oss-scan` states every claim with the model section
  it summarises (the scanner audits offline, so a link never stands in for
  the statement), routes a line the model does not support to
  `security-model-update` as a model gap, and stamps the copy with the
  model URL and the model file's commit, so a stale copy is detectable.
  It never ticks a checklist box, accepts terms or signs a CLA for the
  maintainer, never runs `tools/check` or the built image itself, and
  names the scan programme only in the scanner repository unless the team
  chose in-repo placement.
  Repeat false positives from `security-issue-import-from-scan` close the
  loop the same way: a by-design cluster becomes a model-update candidate,
  then a scanner-copy refresh.
  `security-issue-sync` closes a run that recorded a disposition with an offer, never a run,
  of `security-model-update` over the decisions since the model's last revision (#2738;
  [security issue lifecycle](security-issue-lifecycle.md)).

## Out of scope

- Writing the model rubric. That is the external Alpha-Omega
  specification; the framework cites section numbers as coordinates into
  it and does not vendor, mirror, or fork it.
- Routing an individual inbound report — that is
  [`security-issue-triage`](security-issue-lifecycle.md).
- Bug hunting. A model describes the project as it is, not its defects; a
  vulnerability found while modelling goes to the security process.
- Installing the external skill set. The rubric is referenced by URL; no
  skill-source descriptor or pinned fetch is wired in. Setup recommends the
  plugin and the pre-flight reminds about it; neither installs it.

## Acceptance criteria

1. Each skill is confirm-before-apply: no PR pushed and no mail drafted
   into an outbox before the artefact has been shown and approved.
2. Verify reports a per-repository grid, never a collapsed verdict, and
   fails hard only on discoverability.
3. The update loop's regression check is blocking: a proposal that would
   close a historically fixed report does not ship, and is resolved only
   by narrowing.
4. No proposed model diff contains reporter identity, tracker contents, an
   unpublished CVE ID, or detail of an unfixed issue.
5. The PR scaffold is idempotent and never edits existing prose.
6. Every claim in a scanner `threat_model.md` cites the model section it
   summarises, a claim the model lacks is reported as a gap rather than
   written, and the copy records the model commit it came from (#1786).
7. A model records its rubric as the §1.1 row `Rubric | <implementation> <version>
   @ <commit>` (for `alpha-omega`, `Alpha-Omega threat-model <version> @ <commit>`):
   prepare writes it, update keeps it, and verify reports a header without a version,
   or one that differs from the implementation in use, as a soft gap
   that never changes the grade. The plugin itself is recommended, never installed
   ([adoption and setup](adoption-and-setup.md), item 46).

## Validation

```bash
uv run --project tools/skill-and-tool-validator --group dev skill-and-tool-validate
uv run --directory skills --project . python -m pytest security-model-verify/tests/
```

## Known gaps

- The eval suites (35 cases across 7 steps) cover the decision points —
  discoverability remediation split, completeness grading,
  disposition mapping, the known-non-finding entry rules, the regression
  gate, the consent gate, and provenance tagging; `pointer-routing` suites
  in `security-model-prepare` and `security-model-verify` (2 cases each)
  check the step pointers. They do not cover the
  composition steps (PR body, mail body), which are prose and would need
  structural fixtures.
  <!-- gap-closes-when: none (narrative) -->
- Delegation to an external implementation (today `alpha-omega`) is by
  reference, so a session without its skills installed falls back to
  `built-in` and follows the published rubric by URL rather than invoking its
  specialists. Wiring it as a pinned skill
  source is a deliberate non-goal today, not an oversight.
  <!-- gap-closes-when: none (narrative) -->
