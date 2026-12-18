<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Plan: repository hardening in the repo-health family](#plan-repository-hardening-in-the-repo-health-family)
  - [Phases](#phases)
  - [Lanes](#lanes)
  - [Tasks](#tasks)
  - [Issues](#issues)
  - [Verification](#verification)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Plan: repository hardening in the repo-health family

Implementation plan for [Repository hardening in the repo-health family](2026-12-12-repo-hardening.md).
Per the [designs convention](README.md), this plan is folded into the design and deleted once the work has landed and been piloted.

## Phases

Each phase ends with something usable, and tasks inside a phase run in parallel where their dependencies allow.

| Phase | Outcome | Tasks |
|---|---|---|
| A. Foundations | Configuration, state, catalogue data, the read and write ops the skills need, secure single sign-on access for the cloud CLIs; cleanups of the current family | T1–T7 (with T6a, T6b) |
| B. Read-only audit | `repo-hardening-audit` checks files, workflows, GitHub settings and cloud accounts, honours opt-outs and records its state | T8–T16 |
| C. Changes and adoption | `repo-hardening-apply` drafts and applies changes per management model, cloud changes as Terraform or OpenTofu with a reviewed plan and apply workflow; the preflight suggests the audit; `setup adopt` configures the family | T17–T21 (with T20a, T20b) |
| D. Release | CI-mode template, documentation, evals, pilots, and the spec and design brought up to date | T22–T27 |

Phase B can start as soon as T1, T2 and T3 land; T4–T7 continue alongside it.
Phase C tasks start as soon as their own dependencies land, not when all of phase B is done.

## Lanes

Work that touches different parts of the tree can proceed in parallel lanes:

| Lane | Tasks | Area |
|---|---|---|
| Platform | T1, T2, T19, T21 | configuration, state, preflight, adopt |
| Audit | T3, T4, T8, T9, T13, T17 | catalogue, audit skeleton, file checks, output, file recipes |
| GitHub | T5, T11, T18 | vetted GitHub settings ops, API checks, settings changes |
| Cloud | T6, T6a, T6b, T12, T14, T15, T16, T20, T20a, T20b | cloud dispatcher, single sign-on access, approval wiring, contract, adapters, configuration-as-code templates and checks, cloud drafts |
| Workflows | T7, T10 | zizmor integration and the family cleanups |
| Release | T22–T27 | template, documentation, evals, pilots |

## Tasks

| # | Task | Files | Depends on | Status |
|---|---|---|---|---|
| T1 | Configuration: the `repo_health.hardening` block (model, admin contact, interval, opt-outs with reason and `until`, categories, priorities, `share_state`, `cloud`), schema, validation in the preflight, personal-layer precedence | `plugins/magpie-setup/templates/repo-health-config.md`, `tools/magpie-python` helpers, tests | – | To do |
| T2 | State: `repo-health-state.json` read and write in the personal layer, atomic write, schema version, inputs fingerprint | `tools/magpie-python` helpers next to `reconciled.json`, tests | – | To do |
| T3 | Catalogue as data: one entry per measure (`id`, `category`, `title`, `check_kind`, `needs_admin`, `applies_to`, `default_priority`, `detect`, `zizmor_audits`, `routes`, `origin`) and a validator in CI that also refuses ASF wording in `applies_to: all` entries | `plugins/magpie-repo-health/skills/repo-hardening-audit/catalogue.yaml`, validator, tests | – | To do |
| T4 | Per-measure pages: what it does, how it is checked, routes per model, known pitfalls | `plugins/magpie-repo-health/skills/hardening-audit/checks/<ID>.md` | T3 | Done |
| T5 | Vetted GitHub settings ops: reads (rulesets, branch protection, environments and branch policies, secret and variable names, Actions permissions and fork approval policy, repository settings, security features, immutable releases, `permissions.admin`) and writes (rulesets, environments, merge options, Actions permissions, security features) with argument validation | `tools/vetted-ops/`, policy, tests with recorded responses | – | To do |
| T6 | `vetted-op-cloud` dispatcher: closed catalogue of describe, list and get calls for AWS, Google Cloud and Azure, no shell, no flag or path injection, scope from policy, credential fields stripped from output, unknown operations refused | `tools/vetted-ops/`, tests with recorded output | – | To do |
| T6a | Cloud access through single sign-on: dedicated configuration folders under `~/.config/apache-magpie/cloud/`, login guides per provider (IAM Identity Center, `gcloud auth login` with service-account impersonation, `az login` through Entra ID), the dispatcher's check that the active credential is single sign-on or impersonation, refusal of key-based profiles | `tools/vetted-ops/`, `docs/repo-health/`, tests | T6 | To do |
| T6b | Approval and isolation wiring: sandbox exclusion and `ask` rule for `vetted-op-cloud`, deny rules for the credential folders and the providers' default folders, a PreToolUse hook that refuses direct `aws`, `gcloud` and `az` calls, checks in `isolated-setup-verify` | `tools/agent-isolation/`, `tools/vetted-ops/hooks/`, `plugins/magpie-setup/skills/isolated-setup-verify/`, tests | T6 | Done |
| T7 | Cleanups: `ci-runner-audit` reads its config keys; `license-compliance-audit` key names aligned with the template; `dependency-license-audit` declares `requires_config` and documents `managers`; audit skills write to scratch instead of `/tmp` | the affected SKILL.md files and template | – | To do |
| T8 | Audit skeleton and profile selection: SKILL.md (`mode: Triage`, `requires_config`), inputs, profile chosen on every run (`asf` only from `organization: ASF`; otherwise the API admin check), catalogue filtered by `applies_to` before any check | `…/repo-hardening-audit/SKILL.md` | T1, T3 | To do |
| T9 | File checks: every R measure against a shallow clone; `.asf.yaml` parsed only under `asf`; fixture repositories passing and failing each measure, and a generic fixture with an `.asf.yaml` that yields no ASF output | `…/repo-hardening-audit/scripts/check_files.py`, tests | T8 | To do |
| T10 | zizmor integration: machine-readable output from `workflow-security-audit`, mapping onto H-WF IDs, opt-outs mirrored into its zizmor configuration | `workflow-security-audit`, audit scripts, tests | T3, T7 | Done |
| T11 | API checks: every A measure through the T5 reads; missing permission yields UNKNOWN with the field to confirm; ASF declared-versus-live comparison | audit scripts, tests | T5, T8 | To do |
| T12 | Cloud contract and conformance suite: record types, operation interface, provider-neutral evaluation of H-CL, shared scenarios | `…/repo-hardening-audit/scripts/cloud/contract.py`, `tests/cloud/conformance/` | T3 | Done |
| T13 | Opt-outs, priority, output and state write: `until` expiry, personal opt-outs marked, summary tables, requests section, state recorded | audit scripts, SKILL.md, tests | T1, T2, T8 | To do |
| T14 | AWS adapter | `scripts/cloud/aws.py`, fixtures | T6a, T6b, T12 | Done |
| T15 | Google Cloud adapter | `scripts/cloud/gcp.py`, fixtures | T6a, T6b, T12 | Done |
| T16 | Azure adapter | `tools/repo-hardening/src/repo_hardening/cloud/azure.py`, fixtures | T6a, T6b, T12 | Done |
| T17 | Apply, file changes: recipes per measure (workflows, `dependabot.yml`, `CODEOWNERS`, `SECURITY.md`, and `.asf.yaml` under `asf`), local commits through vetted ops, PR drafts, the commits@ reminder under `asf` | `plugins/magpie-repo-health/skills/repo-hardening-apply/`, recipe tests | T9 | To do |
| T18 | Apply, settings: `self-admin` batch through the T5 writes with read-back and stop on failure; INFRA ticket templates (`asf`); request templates (`delegated`) | `…/repo-hardening-apply/`, `templates/`, tests | T5, T11 | To do |
| T19 | Scheduled suggestion in the shared preflight: interval and fingerprint, one-line suggestion with the last GAP count, `last_suggested_at` recorded, never runs the audit | `setup_preflight`, tests | T1, T2 | To do |
| T20 | Apply, cloud drafts: Terraform or OpenTofu changes per provider for each H-CL gap, marked as access or workload layer, with the apply order; never planned or applied by Magpie | `…/repo-hardening-apply/recipes/cloud/`, tests against the conformance scenarios | T14, T15, T16, T20a | Done |
| T20a | Cloud configuration templates: access and workload layers per provider (OIDC federation, plan and apply identities pinned to environments and numeric IDs, state backend), the plan and apply workflow with a credential-free check job, both environments, scheduled drift plan; Terraform and OpenTofu variants; validated with `init -backend=false` and `validate` in CI | `plugins/magpie-repo-health/skills/repo-hardening-apply/templates/cloud/`, tests | T12 | Done |
| T20b | Audit of cloud configuration as code: H-CL-09 to H-CL-12 (code present and layered, lock-file platforms, workflow and environments, state backend, drift run) | audit scripts, tests | T9, T11, T14 | Done |
| T21 | Adopt flow: ASF confirmation or API admin check, admin contact, opt-out walk-through, interval, cloud providers with the single sign-on login steps the maintainer runs, Terraform or OpenTofu choice and optional scaffolding from T20a, config written in the adopt commit, baseline audit | `plugins/magpie-setup/skills/setup/`, adopt tests | T1, T6a, T13, T19, T20a | Done |
| T22 | CI-mode workflow template: weekly, read-only token, file checks and zizmor, opt-outs honoured, opens nothing | `plugins/magpie-setup/templates/workflows/repo-hardening.yml` | T9, T10 | Done |
| T23 | Documentation: family pages, the `.asf.yaml` capability table next to the catalogue, `docs/modes.md` rows | `docs/repo-health/`, `docs/modes.md` | T13, T21 | Done |
| T24 | Eval suites for both skills | `tools/skill-evals/evals/repo-hardening-*` | T13, T18 | To do |
| T25 | Token restamp for edited skills and `prek run --all-files` | `measured_tokens:` frontmatter | T23, T24 | Done; token counts now computed on demand by `tools/skill-token-count` |
| T26 | Pilots: an ASF repository, a `self-admin` repository and a `delegated` repository, with at least one cloud provider configured | adopter repositories | T17, T18, T21 | To do |
| T27 | Spec status to `experimental`, plan folded into the design and deleted | `tools/spec-loop/specs/repo-hardening.md`, this plan | T26 | To do |

## Issues

After this design is merged, the work is tracked as one umbrella issue with sub-issues:

- The umbrella issue links the design, the plan and the spec, and lists the phases.
- Each task becomes a sub-issue, except where tasks are small enough to share one: T25 joins T23, and T27 closes the umbrella.
- Each sub-issue records its dependencies as GitHub "blocked by" relations, following the "Depends on" column.
- Sub-issues with no open blocker are ready to pick up, so the lanes above can be worked on in parallel.

## Verification

- Every task lands with tests; the catalogue validator, the conformance suite and the profile-selection tests run in CI.
- `uv run --project tools/skill-and-tool-validator --group dev skill-and-tool-validate` passes for the new skills.
- The cloud templates pass `init -backend=false` and `validate` with both Terraform and OpenTofu, and their workflow passes zizmor.
- The pilots show, for each management model, a first audit, a change applied or drafted for each route, and a second audit that shows the change as PASS.
