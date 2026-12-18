<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Utilities family (framework meta-skills)
status: stable
kind: feature
mode: infra
source: >
  README.md § Skill families (utilities); docs/utilities/README.md;
  docs/modes.md § Meta. Implemented by the skills, the optimizer agent and
  the harness hooks of plugins/magpie-utilities/.
acceptance:
  - Every utilities skill carries family utilities and mode Meta, and sits
    outside the maintainership-mode taxonomy.
  - No utilities skill changes a tracker, a label set or shared
    infrastructure on its own; file edits are proposals the user reviews.
  - Public surfaces (a framework issue, a sweep PR) are created only after
    explicit confirmation, and a framework issue only after the
    public-disclosure scrub.
---

# Utilities family

## What it does

The utilities family holds the framework's meta-skills:
the tools for discovering, writing and maintaining skills and agent-instruction files,
rather than for running a maintainership mode on a project.
Nothing in it acts on a project's issues, PRs or contributor threads.

- `list-skills` prints a live index of the installed skills, grouped by family,
  generated from `SKILL.md` frontmatter on every run.
- `write-skill` scaffolds a new skill, or brings an existing one up to the current conventions,
  and validates it before it ships.
- `optimize-skill` makes an existing skill leaner without changing its behaviour,
  validating before and after each approved pass.
- `optimize-agents-md` does the same for an agent-instruction file (`AGENTS.md`, `CLAUDE.md`),
  proving every rule survived each approved change.
- `skill-reconciler` compares two near-duplicate skills and classifies each difference;
  its own contract is [`skill-reconciler.md`](skill-reconciler.md).
- `prepare-for-agents` walks a maintainer through preparing a repository for agentic contributions,
  or re-checking one, handing each phase to the skill that owns it.
- `report-framework-issue` files a redacted issue against the framework repository
  when a skill, tool or doc misbehaves.
- `pre-release-sweep` finds where the framework drifted from its specs, docs, principles and evals before a release,
  and which open issues are already resolved,
  and lands each fix as its own small PR.

## Where it lives

- Plugin: `plugins/magpie-utilities/`, the utilities family; every skill, agent and hook under it maps here.
- Family docs: `docs/utilities/`.
- Skills: `list-skills`, `write-skill`, `optimize-skill`, `optimize-agents-md`, `skill-reconciler`, `prepare-for-agents`, `report-framework-issue`, `pre-release-sweep`.
- Read-only diagnosis agent: `plugins/magpie-utilities/agents/optimizer.md`.
- Harness hooks with their tests: `plugins/magpie-utilities/hooks/`
  (commit attribution, the report-issue guard, the skills and prepare-for-agents commands, the token-meter band).
- Eval suites: one per skill in the skill-evals tree, named for the skill;
  `spec-scope` maps a suite to the skill's plugin directory.

## Behaviour & contract

- **Meta, not a maintainership mode.** Every skill declares `family: utilities` and `mode: Meta`.
- **No unattended state change.** `list-skills` is read-only.
  `write-skill`, `optimize-skill` and `optimize-agents-md` only create or edit files under the user's control,
  which the user reviews before committing;
  each optimization pass runs only after the user approves it.
- **The optimizer agent changes nothing.** It has only `Read`, `Grep` and `Glob`,
  returns a ranked proposal for one over-budget file,
  and the passes the user picks run through `optimize-skill` or `optimize-agents-md`.
- **Framework issues are scrubbed and confirmed.** `report-framework-issue` gathers the problem from the user,
  never the raw session transcript,
  runs a mandatory public-disclosure scrub,
  and files through `gh issue create --web` only after the user reviewed the scrub and confirmed.
  Adopter `extra_scrub_terms` add to the scrub; they never shorten it.
- **The pre-release sweep is read-only until its plan is approved.**
  Findings are verified against the current `main` before they count,
  each PR carries one concern,
  every git step is a vetted operation the maintainer confirms,
  no check is weakened to make it pass,
  and no issue is closed without the maintainer's confirmation.
- **Adopter files.** Eval suites for an adopter's own skills and instruction files live under `.apache-magpie-overrides/evals/`;
  a house style the rewrite pass learns is kept in `.apache-magpie-overrides/optimize-skill.md`.

## Out of scope

- Running a maintainership mode on a project's issues, PRs or threads: the other families own that.
- Rewriting either skill a reconciliation compares: `skill-reconciler` proposes, it never edits.
- Filing a framework issue without the scrub, or from a transcript instead of the user's account of the problem.

## Acceptance criteria

1. Every `SKILL.md` under `plugins/magpie-utilities/skills/` validates under `skill-and-tool-validate`
   and declares `family: utilities` and `mode: Meta`.
2. Every utilities skill ships an eval suite under `tools/skill-evals/evals/`.
3. The optimizer agent's tool list holds no tool that edits files or runs commands.
4. `report-framework-issue` files only through `gh issue create --web`, after the scrub and an explicit confirmation.

## Validation

```bash
test -f plugins/magpie-utilities/agents/optimizer.md
test -f docs/utilities/README.md
uv run --project tools/skill-and-tool-validator --group dev skill-and-tool-validate
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/list-skills/
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/report-framework-issue/
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/pre-release-sweep/
```

## Known gaps

- **The family README's skill table is incomplete.**
  `docs/utilities/README.md` lists neither `report-framework-issue` nor `pre-release-sweep`,
  and its Status line still states a skill count.
- **The hooks have no family-level description.**
  The hooks under `plugins/magpie-utilities/hooks/` carry tests but no doc that says what each one guards or registers.
