<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Product overview

Apache Magpie is a **project-agnostic
framework for agent-assisted repository maintainership and development**.
It is not an application with a `src/` tree — it is a substrate plus a
catalogue of agent-readable **skills** (Markdown + YAML) and deterministic
**tools** (`uv`/Python). The specs in this directory describe that
functionality so the build loop can keep the code in sync with the
intended behaviour.

These specs are **unordered** — the filename is a topic, not a priority.
What to build next comes from [`../IMPLEMENTATION_PLAN.md`](../IMPLEMENTATION_PLAN.md),
not from any numbering.

## Substrate

Issue/PR ingestion, GitHub write-back, mail threading, audit logging, and
pluggable adapters for the systems a project already uses (Gmail,
PonyMail, Jira, GitHub, Vulnogram). Per-project configuration declares
which modes are on, eligible change classes, reviewers, and where reports
come from.

## The modes (MISSION taxonomy)

Each mode is an independently toggleable set of skills. Maturity mirrors
[`docs/modes.md`](../../../docs/modes.md):

| Mode | Spec | Maturity |
|---|---|---|
| Agentic Triage | [triage-mode.md](triage-mode.md) | stable (security) / experimental (PR, issue, contributor-nomination) |
| Agentic Mentoring | [mentoring-mode.md](mentoring-mode.md) | experimental (7 skills) |
| Agentic Drafting | [drafting-mode.md](drafting-mode.md) | stable (security) / experimental (issue, audit-finding-fix, release-announce-draft) |
| Agentic Pairing | [pairing-mode.md](pairing-mode.md) | experimental (3 skills) |

> **Agentic Autonomous** is the fifth MISSION mode but is deliberately **off** by
> sequencing policy; even when on, it only analyses and proposes, and every
> merge is confirmed by a maintainer (possibly in a batch) — it has no
> implementation and nothing to build, so it is documented as a boundary
> in [`docs/modes.md`](../../../docs/modes.md), not as a spec here.

## Cross-cutting functionality

| Area | Spec |
|---|---|
| Security-issue lifecycle (the load-bearing use case) | [security-issue-lifecycle.md](security-issue-lifecycle.md) |
| Release-management lifecycle (experimental — all 10 skills shipped) | [release-management-lifecycle.md](release-management-lifecycle.md) |
| Release-management skill contracts (boundaries, per-skill scope, adopter keys) | [release-management-skills.md](release-management-skills.md) |
| Privacy-LLM gate + PII redaction | [privacy-llm-gate.md](privacy-llm-gate.md) |
| Agent isolation / layered sandbox | [agent-isolation-sandbox.md](agent-isolation-sandbox.md) |
| Sandbox diagnostics — catalog, hint hook, doctor, verify | [sandbox-diagnostics.md](sandbox-diagnostics.md) |
| Container gateway — podman / docker inside the sandbox | [container-gateway.md](container-gateway.md) |
| SBOM pipeline — one CycloneDX SBOM per artifact (proposed) | [sbom-pipeline.md](sbom-pipeline.md) |
| CVE tooling | [cve-tooling.md](cve-tooling.md) |
| Security reporting & dashboards | [security-reporting.md](security-reporting.md) |
| Adoption & setup | [adoption-and-setup.md](adoption-and-setup.md) |
| Adapters (Gmail / maildir / PonyMail / Jira / GitHub / SourceHut / VCS / change-request / mail-source / asf-svn / forwarder-relay / mail-archive / mail-patch / jira-patch / github-body-field / github-rollup) | [adapters.md](adapters.md) |
| Project-agnosticism (de-ASF coupling) | [project-agnosticism.md](project-agnosticism.md) |
| Meta & quality tooling | [meta-and-quality-tooling.md](meta-and-quality-tooling.md) |
| Utilities family (framework meta-skills) | [utilities-family.md](utilities-family.md) |
| Spec-loop runner (plan/build/update/consolidate + headless harnesses) | [spec-loop-runner.md](spec-loop-runner.md) |
| Reviewer routing (experimental, Agentic Triage) | [reviewer-routing.md](reviewer-routing.md) |
| Cross-project skill reconciler (experimental, infra) | [skill-reconciler.md](skill-reconciler.md) |
| Maintainer-education stream (experimental — release-blocking per PRINCIPLE 19) | [maintainer-education.md](maintainer-education.md) |
| Security-model preparation (produce / verify / update the project's own model) | [security-model-preparation.md](security-model-preparation.md) |
| Marketplace distribution (plugin manifests, per-family plugins, versioning) | [marketplace-distribution.md](marketplace-distribution.md) |
| Organizations (governance + backend defaults grouped per org) | [organization-adapters.md](organization-adapters.md) |
| Issue-management family | [issue-management-family.md](issue-management-family.md) |
| PR-management family | [pr-management-family.md](pr-management-family.md) |
| Repo-health audits | [repo-health-family.md](repo-health-family.md) |
| Repository hardening (proposed) | [repo-hardening.md](repo-hardening.md) |
| Contributor-growth family | [contributor-growth.md](contributor-growth.md) |
| Emeritus transitions and contributor offboarding (proposed) | [contributor-offboarding.md](contributor-offboarding.md) |
| Good-first-issue backlog sweep | [good-first-issue-sweep.md](good-first-issue-sweep.md) |
| Codex first-class skill runtime | [codex-runtime.md](codex-runtime.md) |
| GitHub Copilot skill runtime | [copilot-runtime.md](copilot-runtime.md) |
| Spec-gap staleness verification (experimental) | [spec-gap-staleness.md](spec-gap-staleness.md) |
| Per-skill write lock for batch skills | [batch-write-lock.md](batch-write-lock.md) |
| Per-item failure budget + harness-outage exclusion for batch skills (experimental — step 1 shipped) | [batch-failure-budget.md](batch-failure-budget.md) |
| Vetted command surface (fixed-shape forge ops) | [vetted-command-surface.md](vetted-command-surface.md) |
| Adversarial review by other models (experimental — tool and plugin shipped, consumers not yet wired) | [adversarial-review.md](adversarial-review.md) |

## The non-negotiables every area inherits

- **Human-in-the-loop on every state change.** Outputs are proposals;
  the human confirms. (`docs/rfcs/` holds the normative statement; this
  spec system respects it as a constraint and never edits it.)
- **Drafts, never sends; the human presses the button** — no skill calls
  `git push` / `gh pr create` on autopilot.
- **Secure sandbox by default**, vendor neutrality, privacy by design.

## How these specs are built

The build loop (see [`../README.md`](../README.md)) compares each spec
against the code and turns the gaps into work items in the plan — one
work item, one branch, one PR.
