<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Agentic Mentoring mode
status: experimental
kind: feature
mode: Mentoring
source: >
  MISSION.md § Technical scope (Mentoring) — "the highest-value
  project-side mode and the one off-the-shelf agent tooling skips".
  docs/modes.md § Mentoring. The tone guide, hand-off protocol and
  adopter contract were first written as tools/spec-loop/specs/mentoring-mode.md, ahead of
  any skill code, and now live in this spec. MISSION.md names
  onboarding latency as one of the two loudest ecosystem complaints;
  authoring newcomer-ready good first issues targets it directly.
acceptance:
  - The Agentic Mentoring contract in this spec (tone guide, hand-off
    protocol, adopter knobs) is reviewable independently of any runtime skill.
  - The first skill ships flagged mode Mentoring + experimental and joins
    threads in a teaching register, never gatekeeps.
  - Hand-off to a human is explicit when scope exceeds the agent.
  - The good-first-issue authoring skill drafts net-new, newcomer-ready
    issues (scope, code pointers, contributing-doc links, effort estimate)
    and never files them without maintainer confirmation.
  - The first-contact welcome skill greets first-time contributors with
    project-convention pointers, never posts without confirmation, and
    skips repeat contributors.
---

# Agentic Mentoring mode

## What it does

Joins issue and PR threads in a deliberately teaching register:
clarifying questions, pointers to project conventions and docs, an
explanation of *why* a change is being asked for, paired examples from
similar prior PRs, and a clean hand-off to a human reviewer when the
question exceeds what an agent should answer. MISSION names this the
contributor-empowerment lever the wider ecosystem most needs.

A second capability turns small, well-bounded tasks into
net-new *good first issues*. It takes a known gap or a maintainer-supplied
small task and drafts a self-contained issue a newcomer can pick up
without prior repo context: the draft states the scope, links the relevant
code and the project's contributing docs, lists acceptance criteria, and
gives a rough effort estimate. Lowering onboarding latency is the point. A
good first issue that is genuinely self-contained is the cheapest on-ramp
a project can offer a first-time contributor.

## Where it lives

- Family overview: `docs/mentoring/README.md`; the contract is the
  Behaviour & contract section below.
- Plugin: `plugins/magpie-mentoring/`, with its docs in `docs/mentoring/`; every skill under its `skills/`, and each skill's eval suite, maps here.
- Skills ship across three plugins, each reachable through a
  `skills/<dir>` symlink: `plugins/magpie-mentoring/skills/`
  (`welcome` as `mentoring-welcome`, `good-first-issue-author`,
  `good-first-issue-sweep`, `newcomer-issue-explainer`,
  `newcomer-pr-discovery`),
  `plugins/magpie-contributor-growth/skills/`
  (`contributor-to-committer`, `onboarding-concierge`), and
  `plugins/magpie-pr-management/skills/thread-mentor/`
  (`pr-management-thread-mentor`).
- Adopter config scaffolds in `plugins/magpie-setup/templates/`
  (`projects/_template` is a symlink to it): `mentoring-config.md`
  (`pr-management-thread-mentor`; its `out_of_scope_topics` also gates
  `mentoring-welcome`), `mentoring-welcome-config.md`,
  `good-first-issue-config.md`, `onboarding-concierge-config.md`,
  `newcomer-issue-explainer-config.md`, and `committer-readiness.md`.
- Skill: `pr-management-thread-mentor` — drafts a teaching-register comment on
  a single GitHub issue or PR thread; waits for explicit maintainer
  confirmation before posting. Ships `mode: Mentoring` + `experimental`.
- Skill: `good-first-issue-author`. Drafts one net-new good first issue
  from a supplied known gap or small task, carrying scope, code pointers,
  contributing-doc links, acceptance criteria, and an effort estimate. A
  suitability gate declines candidates that are too large,
  security-sensitive, or need a design or deprecation decision; a
  readiness checklist (R1-R9) gates the draft. Waits for maintainer
  confirmation before any issue is filed via `gh`. Ships `mode: Mentoring`
  + `experimental`, with an eval suite under
  `tools/skill-evals/evals/good-first-issue-author/`.
- Skill: `mentoring-welcome` — drafts a first-contact orientation comment
  for a first-time contributor on a newly opened issue or PR.
  If GitHub returns `NONE` for `author_association`, the current thread must be the user's earliest visible issue or PR in the repository, open or closed.
  All GitHub reads and posting go through vetted-ops.
  An inconclusive lookup stops the skill before drafting.
  The welcome includes a contributing-guide link, community-norm pointers,
  and expected next steps. Does not post for repeat contributors; waits
  for explicit maintainer confirmation before posting. Ships `mode:
  Mentoring` + `experimental`, with an eval suite under
  `tools/skill-evals/evals/mentoring-welcome/`.
- Skill: `contributor-to-committer` — read-only activity brief that
  shows a contributor's GitHub activity next to the adopter's committer
  or PMC reference levels as plain numbers; no status, band, ranking, or
  readiness verdict — the PMC decides. Counts come from `tools/contributor-metrics`, discounted for
  automated and low-signal work, and community signals are collected in
  Step 3 (see [contributor-growth.md](contributor-growth.md)).
  Ships `mode: Mentoring` + `experimental`, with an eval suite
  under `tools/skill-evals/evals/contributor-to-committer/`.
- Skill: `good-first-issue-sweep` — sweeps the open issue backlog for
  existing issues that could be labelled as good first issues. Scores each
  candidate against the G1–G7 suitability rubric and classifies it as
  READY (propose the GFI label), NEAR-MISS (surface specific edits to make
  it GFI-ready), or SKIP. Applies labels only after explicit maintainer
  confirmation; never edits issue bodies. Ships `mode: Mentoring` +
  `experimental`, with an eval suite under
  `tools/skill-evals/evals/good-first-issue-sweep/`.
- Skill: `onboarding-concierge` — answers a newcomer's "how do I
  contribute here" question by grounding the reply in
  `CONTRIBUTING.md` and the project's own docs. Classifies the question
  (setup / workflow / first-issue / out-of-scope), retrieves the
  relevant excerpt, and drafts a concise answer in the teaching
  register; design, security, deprecation, and architectural-taste
  questions are handed to a human maintainer. Produces draft text only.
  Ships `mode: Mentoring` + `experimental`, with an eval suite under
  `tools/skill-evals/evals/onboarding-concierge/`.
- Skill: `newcomer-issue-explainer` — given an open good first issue,
  explains it in beginner terms and sketches an approach (files to read
  first, what "done" looks like, where to ask) without writing any code.
  An issue-assessment gate declines closed, security-sensitive, or
  scope-unclear issues. Nothing is posted without maintainer
  confirmation. Ships `mode: Mentoring` + `experimental`, with an eval
  suite under `tools/skill-evals/evals/newcomer-issue-explainer/`.
- Skill: `newcomer-pr-discovery` — helps new contributors find merged or
  open pull requests worth studying in a target project. Returns a
  ranked, annotated list with each PR's learning value, relevant code
  areas, links to the PR and supporting code, and explicit notes when
  available evidence is limited. Distinguishes merged PRs from open
  ones, keeps open PRs study-only (never a recommendation to contribute
  to them), and makes no PR modifications or reviews. Ships `mode:
  Mentoring` + `experimental`, with an eval suite under
  `tools/skill-evals/evals/newcomer-pr-discovery/`.

## Behaviour & contract

- **Teaching register, never gatekeeping.** The most sensitive surface
  in the project (MISSION § Particular care): a condescending agent that
  drives a contributor away is not patchable. Tone is the project's to
  set (`mentoring-config.md`).
- Read-only / drafts replies for human review; never closes or rejects a
  contributor's work on its own.
- Explicit hand-off protocol when the question is out of the agent's
  depth.
- **Good first issues are drafted, never filed.** The authoring skill
  emits one issue draft for maintainer review and only files it (via `gh`)
  after explicit confirmation. It sources candidates from supplied known
  gaps or maintainer-named small tasks; it does not invent work or scope a
  task beyond what a newcomer can finish unaided.

### Scope

Agentic Mentoring joins issue and PR threads in a teaching register. The
agent's job is to lower the barrier to a contributor's *next
useful action*. Concretely, in scope:

- **Clarifying questions** when the contributor's first message
  is ambiguous (missing repro, missing version, missing intent),
  so a human reviewer's first read is a productive one.
- **Pointers to project conventions** with a direct link, when
  the contributor is missing a piece of repo context they could
  have found themselves but did not.
- **Explanation of *why*** a request was made, when the
  contributor pushes back on a maintainer's review comment ("why
  does this need a test?", "why split the PR?").
- **Paired examples from prior PRs** when a similar pattern has
  shipped before and a one-line link saves the contributor
  several hours.
- **Hand-off** to a human when the question exceeds what an
  agent should answer (architectural taste, security-sensitive
  design, deprecation timing, anything embargoed).

### Triggers

Agentic Mentoring never posts unprompted on a thread it has not been
invoked on. The skill is opt-in per invocation. Three trigger
paths:

1. **Maintainer-on-demand**. A maintainer runs
   `/magpie-pr-management:thread-mentor <pr-number>`. The skill
   reads the thread, decides whether a mentoring intervention is
   warranted, drafts the comment, and waits for the maintainer
   to confirm before posting.
2. **First-contact filter**. After
   [`pr-management-triage`](../../../plugins/magpie-pr-management/skills/pr-triage/SKILL.md)
   classifies a PR as "first contributor, missing repro" (or
   equivalent triage flag), the maintainer can chain
   `/magpie-pr-management:thread-mentor` on that PR. The two skills compose;
   Agentic Mentoring does not run inside Agentic Triage by default.
3. **Issue-thread invocation**. Same opt-in, on issues rather
   than PRs, for the "missing version / missing repro" case.

Why no auto-fire: posting a teaching-register comment without
explicit human authorization risks the agent talking past a
maintainer who is mid-conversation with the contributor, or
posting on a thread where the maintainer has *deliberately* not
replied yet. Auto-fire is a Agentic Autonomous-shaped problem and inherits
Agentic Autonomous's sequencing constraint.

### Teaching register — tone guide

The contributor is the audience, not the maintainer. The
agent's voice is **patient, specific, and short**. It is not
formal. It does not lecture. It does not perform empathy. The
reader should leave the comment knowing what to do next, not
feeling managed.

#### Voice

- **First line states the action**, not the meta. "Could you add
  the version you're running? Find it via …" not "I noticed
  your issue and would love to help by asking a clarifying
  question."
- **Link, don't quote**. Pointers to docs go as a single inline
  link with a short label. Do not paste the docs back at the
  contributor.
- **One ask per comment**. If the contributor is missing three
  things, ask for them as a numbered list, not three sequential
  paragraphs.
- **No hedging**. "This is a known pattern, see PR #1234" not
  "It seems like this might possibly be similar to PR #1234,
  although I'm not certain". The hedge tax falls on the
  contributor, who then has to decide how seriously to take the
  pointer.

#### Forbidden

- Praise without specificity. "Great question!" and "Thanks for
  the contribution!" are noise. They train the contributor to
  skim.
- Restating the contributor's message back to them. "So what
  you're saying is …" — the contributor knows what they said.
- AI self-reference outside the attribution footer. The footer
  says it once; the body should not.
- Speaking for the maintainer. "The maintainers will probably
  want X" — Agentic Mentoring does not predict maintainer decisions. It
  says "a maintainer will reply on this; in the meantime,
  here's the convention" and stops.

#### AI-attribution footer

Every contributor-facing comment ends with the same footer
convention used by
[`pr-management triage render`](../../pr-management/README.md#triage-render--the-contributor-facing-bodies),
adjusted to name the mentoring step rather than the triage
step. The expansion lives in the adopter's
`<project-config>/mentoring-config.md → ai_attribution_footer`.

The footer is non-negotiable: it calibrates the contributor's
trust (AI-drafted, may be wrong) and points at the project's
documented two-stage process.

### Hand-off protocol

The agent bows out and pings a human when:

1. The contributor pushes back on a substantive design point.
   Agentic Mentoring answers "why is this convention" once. If the
   contributor disagrees, Agentic Mentoring does not argue; it pings the
   maintainer.
2. The question touches security, embargoed work, deprecation
   timing, or anything not covered by public documentation.
   Agentic Mentoring does not improvise on these surfaces.
3. The thread reaches `<max_agent_turns>` (configurable, default
   2). After that the agent stops engaging on the thread
   regardless of content.
4. The contributor explicitly asks for a human ("can a
   maintainer look at this?").

The hand-off is one comment: a `@`-mention of the configured
maintainer team, a one-line summary of the open question, and
the agent's silence afterwards. The agent does not summarise
the conversation; the maintainer reads the thread.

### Adopter contract

Per-project values live in `<project-config>/mentoring-config.md`.
See the template at
[`projects/_template/mentoring-config.md`](../../../plugins/magpie-setup/templates/mentoring-config.md).
Required keys:

| Key | Purpose |
|---|---|
| `mentoring_invocation_command` | Slash-command name (e.g. `/magpie-pr-management:thread-mentor`). |
| `maintainer_team_handle` | `@<org>/<team>` mentioned on hand-off. |
| `ai_attribution_footer` | Literal footer markdown. Mirrors the triage-footer convention. |
| `convention_pointers` | Table of `{trigger phrase} → {docs link, one-line label}` so the agent links rather than paraphrases. |
| `max_agent_turns` | Integer, default 2. Hard ceiling on consecutive agent comments per thread. |
| `out_of_scope_topics` | Explicit list of topics on which the agent always hands off (security, deprecation, license, etc.). |

### Resolved design decisions

These questions were open before the skills shipped. The answers are
fixed in the shipped implementations.

- **GitHub-only.** `pr-management-thread-mentor` posts to GitHub threads
  only. Mailing-list mentoring stays with the human maintainer; the
  agent has no list-subscriber identity.
- **Attribution footer.** Same wording as the triage footer, different
  step token (`mentoring` vs `triage`). One contributor-trust
  calibration is easier to reason about than two.
- **Every draft reviewed.** Every Agentic Mentoring comment requires explicit
  maintainer confirmation before posting. Pre-authorization is
  Agentic Autonomous-shaped and inherits Agentic Autonomous's sequencing constraint.

## Out of scope

- *Reviewing code*. That is Agentic Triage's
  [`pr-management-code-review`](../../../plugins/magpie-pr-management/skills/code-review/SKILL.md)
  skill. Agentic Mentoring does not approve, request changes, or post inline
  diff comments.
- *Triage routing*. That is Agentic Triage's
  [`pr-management-triage`](../../../plugins/magpie-pr-management/skills/pr-triage/SKILL.md)
  skill. Agentic Mentoring does not assign labels, mark draft, or close PRs.
- *Authoring fixes*. That is Agentic Drafting. Agentic Mentoring does not open PRs or
  edit code.
- *Speaking for the maintainer team* on disputed decisions. Agentic Mentoring says "a maintainer will weigh in" and stops.
- Implementation-detail review that belongs to Agentic Pairing
  ([Pairing](pairing-mode.md)).
- Any contributor-facing message sent without human review.

## Acceptance criteria

1. The Agentic Mentoring contract in this spec is reviewable without any skill code.
2. The first Agentic Mentoring skill validates and carries `mode: Mentoring`.
3. Hand-off-to-human is documented and enforced.
4. The `good-first-issue-author` skill validates, carries
   `mode: Mentoring`, and produces a single newcomer-ready issue draft
   (scope, code pointers, contributing-doc links, acceptance criteria,
   effort estimate) that is never filed without maintainer confirmation.

## Validation

```bash
test -f .agents/skills/magpie-good-first-issue-author/SKILL.md
test -f .agents/skills/magpie-mentoring-welcome/SKILL.md
test -f .agents/skills/magpie-contributor-to-committer/SKILL.md
test -f .agents/skills/magpie-good-first-issue-sweep/SKILL.md
test -f .agents/skills/magpie-onboarding-concierge/SKILL.md
test -f .agents/skills/magpie-newcomer-issue-explainer/SKILL.md
test -f .agents/skills/magpie-newcomer-pr-discovery/SKILL.md
uv run --project tools/skill-and-tool-validator --group dev skill-and-tool-validate
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/good-first-issue-author/
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/mentoring-welcome/
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/good-first-issue-sweep/
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/onboarding-concierge/
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/newcomer-issue-explainer/
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/newcomer-pr-discovery/
```

## Known gaps

- **The family now covers the newcomer journey end to end.**
  All eight skills ship: `pr-management-thread-mentor`, `good-first-issue-author`,
  `mentoring-welcome` (first-contribution welcome / orientation),
  `onboarding-concierge` (how-to-contribute answers),
  `newcomer-issue-explainer` (beginner explanation of a filed issue),
  `newcomer-pr-discovery` (ranked study-PR discovery for newcomers),
  `contributor-to-committer` (readiness path tracker), and
  `good-first-issue-sweep` (backlog curation / labelling). The on-ramp
  supply chain is complete from both the authoring side
  (`good-first-issue-author`) and the curation side (`good-first-issue-sweep`).
- **Mode and plugin do not line up.** The eight `mode: Mentoring` skills
  ship in three plugins (`magpie-mentoring`, `magpie-contributor-growth`,
  `magpie-pr-management`); see
  [contributor-growth.md](contributor-growth.md) § Known gaps.
- **`experimental` — no adopter pilot has run.** All eight shipped skills
  may change shape as adopter pilots and contributor-sentiment evaluations
  land.
- **`good-first-issue-author` and `good-first-issue-sweep` shipped
  `experimental`; no adopter pilot has run live good first issue
  workflows yet.** The G1–G7 suitability thresholds and the R1–R9
  readiness checklist may shift once real backlog candidates flow through
  the skills.
- **`mentoring-welcome` shipped `experimental`; no adopter pilot run.**
  The welcome tone, detecting first-timer vs. repeat contributor, and
  the content of the orientation template may shift once live threads run
  through it.
