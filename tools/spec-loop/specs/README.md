<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Specs

Each file here describes **one functional area of the product** — what it
does, where it lives in the code, the contract it must honour, and its
known gaps. They are modelled on the way a game's specs describe its
battle, magic, and inventory systems: a faithful description of the
intended behaviour that the build loop reconciles the code against.

Filenames are **topics, not ordered identifiers** — there are no number
prefixes, because numbering implies a priority the specs don't have.
Priority lives in [`../IMPLEMENTATION_PLAN.md`](../IMPLEMENTATION_PLAN.md).

## Separate from the RFCs

These specs are **not** RFCs. The RFCs in
[`../../../docs/rfcs/`](../../../docs/rfcs/) are the normative governance
layer ("the constitution"); the loop **respects** them as constraints but
never reads or edits them. Specs are the *functional description of the
actual codebase*. A spec may cite a principle as a constraint; it never
restates one and never lives in `docs/rfcs/`.

## The specs

Start with [`overview.md`](overview.md), then:

- Modes: [`triage-mode.md`](triage-mode.md),
  [`mentoring-mode.md`](mentoring-mode.md),
  [`drafting-mode.md`](drafting-mode.md),
  [`pairing-mode.md`](pairing-mode.md).
- Cross-cutting: [`security-issue-lifecycle.md`](security-issue-lifecycle.md),
  [`release-management-lifecycle.md`](release-management-lifecycle.md),
  [`release-management-skills.md`](release-management-skills.md),
  [`privacy-llm-gate.md`](privacy-llm-gate.md),
  [`agent-isolation-sandbox.md`](agent-isolation-sandbox.md),
  [`cve-tooling.md`](cve-tooling.md),
  [`adoption-and-setup.md`](adoption-and-setup.md),
  [`adapters.md`](adapters.md),
  [`project-agnosticism.md`](project-agnosticism.md),
  [`meta-and-quality-tooling.md`](meta-and-quality-tooling.md),
  [`spec-loop-runner.md`](spec-loop-runner.md),
  [`security-reporting.md`](security-reporting.md),
  [`reviewer-routing.md`](reviewer-routing.md),
  [`skill-reconciler.md`](skill-reconciler.md),
  [`security-model-preparation.md`](security-model-preparation.md),
  [`marketplace-distribution.md`](marketplace-distribution.md),
  [`organization-adapters.md`](organization-adapters.md),
  [`issue-management-family.md`](issue-management-family.md),
  [`pr-management-family.md`](pr-management-family.md),
  [`repo-health-family.md`](repo-health-family.md),
  [`repo-hardening.md`](repo-hardening.md),
  [`contributor-growth.md`](contributor-growth.md),
  [`contributor-offboarding.md`](contributor-offboarding.md),
  [`good-first-issue-sweep.md`](good-first-issue-sweep.md),
  [`codex-runtime.md`](codex-runtime.md),
  [`copilot-runtime.md`](copilot-runtime.md),
  [`maintainer-education.md`](maintainer-education.md),
  [`spec-gap-staleness.md`](spec-gap-staleness.md),
  [`batch-write-lock.md`](batch-write-lock.md),
  [`batch-failure-budget.md`](batch-failure-budget.md),
  [`vetted-command-surface.md`](vetted-command-surface.md),
  [`adversarial-review.md`](adversarial-review.md),
  [`sandbox-diagnostics.md`](sandbox-diagnostics.md),
  [`container-gateway.md`](container-gateway.md),
  [`sbom-pipeline.md`](sbom-pipeline.md),
  [`utilities-family.md`](utilities-family.md).

## Family specs

Every skill family (`plugins/magpie-<family>/` with skills) has a family spec,
and every spec lives here, never under `docs/<family>/`.
A family spec's **Where it lives** names the family's plugin directory and its `docs/<family>/` pages;
`spec-scope` also maps each skill's eval suite to the skill's plugin directory.
That is what lets the loop's update beat refresh the spec when anything in the family changes.
The `spec-family-coverage` prek hook fails when a family has no such spec.

| Family | Spec |
|---|---|
| setup | [`adoption-and-setup.md`](adoption-and-setup.md) |
| security | [`security-issue-lifecycle.md`](security-issue-lifecycle.md) |
| pr-management | [`pr-management-family.md`](pr-management-family.md) |
| issue | [`issue-management-family.md`](issue-management-family.md) |
| repo-health | [`repo-health-family.md`](repo-health-family.md) |
| release-management | [`release-management-lifecycle.md`](release-management-lifecycle.md), with the per-skill contracts in [`release-management-skills.md`](release-management-skills.md) |
| mentoring | [`mentoring-mode.md`](mentoring-mode.md) |
| contributor-growth | [`contributor-growth.md`](contributor-growth.md) |
| pairing | [`pairing-mode.md`](pairing-mode.md) |
| utilities | [`utilities-family.md`](utilities-family.md) |

(Agentic Autonomous, the fifth MISSION mode, is deliberately off and has no
spec — see the note in [`overview.md`](overview.md).)

## Spec format

Frontmatter:

```yaml
---
title: <functional area>
status: experimental   # stable | experimental | proposed | off
kind: feature          # feature | fix | docs | chore
mode: Triage           # Triage | Mentoring | Drafting | Pairing | infra
source: <MISSION.md clause / code paths this area is grounded in>
acceptance:
  - <verifiable criterion>
  - >-
    <a criterion holding ": " or " #", folded so YAML reads it as text>
---
```

The front matter is YAML, and the site and other readers parse it as such.
An acceptance item that holds `: ` or ` #`, or starts with a YAML indicator such as a backtick, is written as a folded block scalar (`- >-`) or quoted; `spec-validate` reports a plain one.

Body sections: **What it does**, **Where it lives**, **Behaviour &
contract**, **Out of scope**, **Acceptance criteria**, **Validation**,
and (optional) **Known gaps** — the gaps are what the loop's plan pass
turns into work items.

Status mirrors [`docs/modes.md`](../../../docs/modes.md): `stable`,
`experimental`, `proposed` (designed in MISSION, no code yet), `off`
(deliberately not built).

## Adding a spec

1. Name the file for its topic (no number prefix).
2. Fill in the frontmatter and the body sections above.
3. Keep **Acceptance criteria** and **Validation** objective — they are
   the loop's backpressure.
