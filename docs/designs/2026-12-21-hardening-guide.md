<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Hardening guide: a paced, explained, resumable path through repository hardening](#hardening-guide-a-paced-explained-resumable-path-through-repository-hardening)
  - [Intent](#intent)
  - [Goals](#goals)
  - [Non-goals](#non-goals)
  - [Anti-goals (a failure even if it works)](#anti-goals-a-failure-even-if-it-works)
  - [Constraints](#constraints)
  - [Approaches](#approaches)
  - [Design](#design)
    - [The flow](#the-flow)
    - [Pausing](#pausing)
    - [Reconciling on resume](#reconciling-on-resume)
    - [Teaching content](#teaching-content)
    - [Saved session](#saved-session)
    - [The `repo-hardening-guide` command](#the-repo-hardening-guide-command)
    - [Optional pre-flight hint](#optional-pre-flight-hint)
  - [Decided](#decided)
  - [Calls made in this design (to check)](#calls-made-in-this-design-to-check)
  - [Left to the builder](#left-to-the-builder)
  - [Related](#related)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Hardening guide: a paced, explained, resumable path through repository hardening

Status: accepted.

## Intent

`hardening-audit` and `hardening-apply` work well for a maintainer who already knows what a branch ruleset, a pinned action or trusted publishing is.
For everyone else they show a long table of IDs at once, with no explanation of why a measure matters, what it protects, or what can break when it is turned on.
Hardening is also rarely finished in one sitting: settings need admins, tickets take days, and a maintainer stops halfway.

The guide gives those maintainers one entry point that:

1. asks how much explanation they want and adapts every later step to it;
2. works out what kind of repository this is and which measures come first, from the priority levels and project types that already exist;
3. walks the measures one at a time, explaining each at the chosen depth, and hands the chosen ones to `hardening-apply`;
4. can be paused at any prompt, and picks up where it stopped in the next session.

## Goals

- A new skill, `hardening-guide`, in the repo-health family, that orchestrates the existing audit and apply skills.
- Teaching content in separate files, written once and shown at three depths.
- A saved guide session (learning choice, repository kind, plan, progress) that survives the end of the agent session.

## Non-goals

- No change to what `hardening-audit` checks or what `hardening-apply` writes. They stay usable directly, unchanged in behaviour.
- No quiz scoring, certificates or tracking of what someone has learned beyond the terms they said they know.
- No saved session in an agent's own memory store: Magpie skills must work in every supported harness, so the session lives in the repo-health state file, and the memory holds at most a pointer to it.

## Anti-goals (a failure even if it works)

- The guide applies something without the confirmations `hardening-apply` already requires.
- The teaching text frightens rather than informs: every "if you skip this" names a concrete attack or failure, not a vague threat.
- ASF wording (INFRA, `.asf.yaml`, ATR, ASF lists) shown outside the `asf` profile, against golden rule 3 of the audit.
- A resumed session acts on a stale plan: measures fixed or broken since the pause must be re-read first.

## Constraints

- Skill body (after the frontmatter) within 24,000 bytes and under 500 lines; the audit body is already at about 20 KB, so the guide lives in its own skill and pushes detail into sibling files.
- Logic that must be the same every run (building the plan, ordering, state updates, reconciling after a re-audit) lives in Python under `tools/repo-hardening`, like the existing `repo-hardening-*` commands; the skill only calls it.
- The state file `repo-health-state.json` (in the personal layer, mode 0600) validates strictly inside `hardening`; top-level blocks other than `hardening` are preserved, so the guide adds its own top-level block.
- Every state-changing action is a proposal the user confirms (the framework's skill rule); the guide is read-only on the repository except through `hardening-apply`.
- New skill obligations: family-plugin placement and `skills/` symlink, behavioural eval suite under `tools/skill-evals/evals/`, family docs pages (`check-doc-sync.py`), spec update under `tools/spec-loop/specs/`.

## Approaches

- **(A) New `hardening-guide` skill on top of audit and apply.** Chosen by the maintainer.
  Keeps the two existing skills fast for experienced users and within their size budget; the guide owns the pacing, teaching and session.
- **(B) Build the guide into `hardening-audit` and `hardening-apply`.** Rejected: both skills grow past their budget, and the direct run gets slower for people who do not want guidance.
- **(C) A static tutorial page only.** Rejected: it cannot adapt to the repository or remember progress.

## Design

### The flow

```text
start ─► saved session? ─yes─► resume / start over / discard
             │no
             ▼
   1 Learning choice ─► 2 Why harden (full depth only)
             ▼
   3 What kind of repository ─► 4 Audit ─► 5 Plan by priority
             ▼
   6 Walk the plan, one measure at a time ─► 7 Wrap up
   (every prompt from 1 on offers "Pause here")
```

**Step 0 — Resume.**
Read the guide block of the state file.
With a paused session, show a short recap (learning choice, profile, project type, target level, done / remaining counts, the next measure) and ask: resume, start over (keeps the learning choice), or discard.
Before resuming, re-run the audit (Step 4) and reconcile the plan (see *Reconciling*).
Start over is `start --replace`, which keeps the learning choice and the answer to the pointer question.

**Step 1 — Learning choice.** One structured question:

- *New to this* — explain everything: the concept, why, what it achieves, what happens if skipped, the risks of turning it on.
- *Some experience* — then a multi-select of key terms the user already knows; explain only the others when they come up, and keep the rest brief.
- *Familiar* — one line per measure and straight to the decision.

The three map to depths `full`, `targeted` (with `known_terms`) and `brief`.
The choice is saved and can be changed at any prompt ("explain more" / "less").

**Step 2 — Why harden** (`full` only; offered as optional under `targeted`).
A short primer from `learn/why-harden.md`: what attackers do against source repositories and CI, with real, cited incidents, and how the priority levels rank the defences.

**Step 3 — What kind of repository.**
Run `hardening-audit` Steps 1–3 (configuration, profile, project type).
Present the inferred project type as a choice among the four types, with the evidence and each type's meaning at the chosen depth, and the target level it suggests; the user confirms or corrects it and may raise or lower the target.
Under `asf`, ask the RTC/CTR question as the audit does.
Recording `project_type` or `review_policy` in `repo-health-config.md` stays the maintainer's change: the guide shows the line to add and does not write it.

**Step 4 — Audit.** Run `hardening-audit` Steps 4–6 to produce `<scratch>/hardening-summary.json`.
Under `full` / `targeted`, explain PASS / GAP / UNKNOWN / OPTED-OUT once, before the results.

**Step 5 — Plan by priority.**
`repo-hardening-guide start` builds the plan from the summary: the GAP and UNKNOWN measures within the target, ordered by priority level, then category, then ID; measures beyond the target are listed apart as "later".
Show the plan grouped by level ("Critical — do now", "Essential — before the next release", …) with one line each, and how many steps there are.
The user may accept it, drop measures to "later" (`defer`, recorded in `deferred`), or pull a "later" one in (`pull`, which flags the item `pinned` so it stays in the plan whatever the target); `reconcile` leaves both choices in place until the measure passes.

**Step 6 — Walk the plan.** For each measure in order:

1. Explain it at the chosen depth (see *Teaching content*); under `targeted`, explain each unknown glossary term on first use only.
2. Say how the change is made under this profile (file change, settings write, request to admins, INFRA ticket, cloud or publish draft), from the catalogue route.
3. Ask one question: *do it now*, *skip for now*, *I want to opt out* (shows the `opt_outs` entry the maintainer would add, with a reason; writes nothing), *explain more*, or *pause here*.
4. *Do it now* runs `hardening-apply` for that measure (measures sharing a route and file may be batched when the user agrees), with all of apply's own confirmations; the result is recorded as `applied` (committed, PR drafted, setting written, request or ticket drafted).

A measure becomes `verified` only when a later audit reads it as PASS.

**Step 7 — Wrap up.** Summarise what was done, what is waiting on someone else (requests, tickets, open PRs), what was skipped, and suggest re-running the guide after the PRs merge to verify.

### Pausing

Every structured question from Step 1 on includes *Pause here*, and the user can say "pause" / "stop" at any point.
Pausing calls `repo-hardening-guide pause --step N`, which saves the session with status `paused` and the guide step (1 to 7) to pick up from, and prints a recap: what is done, what is in flight, the next measure, and how to resume (run the guide again).
A pause before the audit has run keeps the learning choice only: `start` without a summary saves the choice with an empty plan, and the first `reconcile` builds the plan.
`resume` clears the saved step.
A pause in the middle of `hardening-apply` keeps whatever apply already did (a local commit, a drafted PR) and records the measure as `in_progress` with a note.

### Reconciling on resume

`repo-hardening-guide reconcile` takes the fresh summary and the saved plan:
a measure now PASS becomes `verified`; a `verified` measure now GAP returns to `pending` with a note; new GAPs within the target are appended in priority order and flagged as new; measures whose target or opt-out changed move accordingly.
The recap names every change.

### Teaching content

Sibling files of the skill, `plugins/magpie-repo-health/skills/hardening-guide/learn/`:

- `why-harden.md` — the Step 2 primer.
- `where-progress-is-saved.md` — the comparison shown before the pointer question at the first pause.
- `glossary.md` — one entry per key term (ruleset, required status check, code owners, `GITHUB_TOKEN` permissions, pinning to a commit SHA, `pull_request_target`, OIDC / short-lived credentials, trusted publishing, Dependabot cooldown, provenance and SBOM, self-hosted runner, environment protection, …), each with a one-line definition and a short paragraph.
  The Step 1 multi-select shows a subset of these terms (at most about eight, the ones that unlock the most measures).
- `categories/<BR|WF|SC|CL|DP|RL|CC|MN|ASF>.md` — one concept page per catalogue category: what the area is and the attacks it covers. `ASF.md` and any ASF paragraph elsewhere are shown under `asf` only.

Per measure, the existing reference pages `hardening-audit/checks/H-*.md` gain a `## Why it matters` section with four labelled parts:
**What it is**, **What it protects**, **If you skip it**, **Before you turn it on** (side effects and dangers of applying it: locked-out pushes, bots that stop working, releases that need a new step).
Each part opens with one sentence that stands alone; `brief` shows only the first sentence of *If you skip it*, `targeted` the first sentence of each part plus unknown terms, `full` everything.
Keeping this on the existing pages keeps one page per measure; the guide reads them from `../hardening-audit/checks/`.

A `docs/repo-health/hardening-guide.md` page introduces the guide for maintainers and links the content.

**Rollout.** The catalogue has many measures, so the content lands in stages:
first the skill, the tool, the state block, the glossary, `why-harden.md`, the category pages and `## Why it matters` for every `critical` and `essential` measure;
then the remaining levels, a category at a time.
A page without the section falls back to its title and the category page, and the guide says the detailed explanation is not written yet.
`check-doc-sync.py` (or the catalogue validator) checks that a present `## Why it matters` section has the four labelled parts, each opening with a standalone sentence.
`why-harden.md` and the measure pages cite only public incidents outside the ASF, under the AGENTS.md rule on other ASF projects' vulnerabilities; the maintainers review the security claims in the content PRs.

### Saved session

A new top-level block in `repo-health-state.json`, `hardening_guide`, with its own validation in `setup_preflight/repo_health_state.py` (load and save through the same atomic writer):

```json
"hardening_guide": {
  "status": "paused",
  "started_at": "…Z", "updated_at": "…Z",
  "learning": {"depth": "targeted", "known_terms": ["branch-ruleset", "code-owners"]},
  "profile": "self-admin", "project_type": "publishing", "target_level": 4,
  "review_policy": null,
  "audit_checked_at": "…Z",
  "plan": [
    {"id": "H-WF-04", "level": 1, "status": "applied", "note": "PR drafted", "at": "…Z"},
    {"id": "H-BR-01", "level": 1, "status": "pending", "pinned": true}
  ],
  "later": ["H-BR-08"],
  "deferred": ["H-BR-08"],
  "step": 6
}
```

Statuses: `pending`, `in_progress`, `applied`, `verified`, `skipped`, `opt-out-proposed`.
Status values: `active`, `paused`, `finished`.
No secret, token or setting value is stored; notes are short and written by the tool from fixed templates.

**Memory pointer.** The state file is the source of truth.
The pointer is opt-in, asked per maintainer: at the first pause in a harness with a cross-machine memory store, the guide explains what each place can and cannot do
(from `learn/where-progress-is-saved.md`: the state file works in every harness and never leaves the machine but serves one checkout;
the pointer follows the user to other machines and clones, works only in harnesses with such a store, and names the repository and that its hardening is unfinished)
and asks whether to add the pointer. The answer is saved in the state block and not asked again; the user can change it at any pause.
When the user opts in, pausing also saves one short pointer note:
that a paused hardening guide exists for this repository, when it was paused, and to run `hardening-guide` in that checkout to resume.
The pointer carries no measure IDs, results, gaps or plan, because those describe weaknesses not yet fixed and would leave the machine.
Finishing or discarding the session updates or removes the pointer.
In a harness without a memory store the step is skipped; nothing else depends on it.
Only a memory store that follows the user across machines (a server-side one, such as a memory MCP server) is worth writing to.
A store kept on the local disk, such as Claude Code's built-in auto-memory under `~/.claude/projects/`, reaches no other machine or clone, so the step is skipped there too: the state file already serves this checkout.
The state block records `"pointer": "memory" | "none" | "unasked"` so the question is asked once, and so a resume, finish or discard knows whether there is a pointer to update or remove.

### The `repo-hardening-guide` command

In `tools/repo-hardening`, stdlib only like its siblings, with tests:
`start` (summary → plan; without a summary, the learning choice alone), `show` (recap as JSON and text), `mark --measure ID --status S [--note]`, `pause [--step N]`, `resume`, `reconcile --summary`, `defer` / `pull`, `finish`, `discard`, `set-learning`, `set-pointer`.
It loads and saves the state through the `repo_health_state` module, as `repo-hardening-report` does.

### Optional pre-flight hint

When a paused guide session exists, the shared pre-flight's hardening suggestion may say "a paused hardening guide is waiting" instead of suggesting a fresh audit.
This is a small addition the builder may defer to a follow-up PR.

## Decided

- Approach (A), a separate `hardening-guide` skill (maintainer).
- Saved session in the repo-health state file (works in every harness, never leaves the machine), plus an opt-in, gap-free pointer in a cross-machine memory store, so a session on another machine or clone is reminded; each maintainer is asked at their first pause, with the comparison shown (maintainer, 2026-12-21).

## Calls made in this design (to check)

- Three depths, with a term multi-select for the middle one.
- Measure-level teaching added to the existing `checks/H-*.md` pages rather than a parallel set of files.
- Plan order: priority level, then category, then ID; UNKNOWN measures are in the plan with "confirm" wording.
- The guide never writes `repo-health-config.md`; it shows the lines to add.
- The memory pointer is written only to a store that follows the user across machines; with a local-disk store the step is skipped.
- Teaching content lands in stages (critical and essential first), with a fallback for pages not yet written and a format check.

## Left to the builder

- The exact glossary terms and the subset shown in Step 1.
- Batching rules for measures that share an apply route.
- The capability label (see `docs/labels-and-capabilities.md`) and the eval cases.
- Wording of the teaching text, within the anti-goals above.

## Related

- [Repository hardening design](2026-12-12-repo-hardening.md)
- [Hardening levels](../repo-health/hardening-levels.md)
- [`hardening-audit`](../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md), [`hardening-apply`](../../plugins/magpie-repo-health/skills/hardening-apply/SKILL.md)
