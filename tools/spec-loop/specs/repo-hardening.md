<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Repository hardening
status: proposed
kind: feature
mode: Triage
source: >
  Design docs/designs/2026-12-12-repo-hardening.md and its plan.
  Extends repo-health-family.md with a catalogue of repository-setup measures,
  a read-only audit, a drafting skill, a scheduled suggestion and per-measure opt-outs.
acceptance:
  - repo-hardening-audit writes nothing but its state file.
  - Entries with applies_to asf are evaluated only when project.md declares organization ASF.
  - Every measure can be opted out with a reason, and opted-out measures stay visible in the summary.
  - Every cloud adapter passes the shared conformance suite.
  - No part of the family reads, prints or sets a secret value or changes a cloud resource.
---

# Repository hardening

## What it does

Checks how a GitHub repository is set up against a catalogue of hardening measures:
branch and tag rules, workflows and Actions settings, secrets and deployment environments, the cloud side of CI access, dependency updates, release publishing, the contact channel and monitoring.
For each measure it shows PASS, GAP, UNKNOWN or OPTED-OUT, and routes each change through the channel the project controls.
A drafting skill prepares file changes, drafts requests for settings the user cannot change, and applies settings through the GitHub API when the user is an admin.
Once the family is adopted, the shared preflight suggests the audit on a schedule and when the relevant files change.

## Where it lives

- Design and plan: [`docs/designs/2026-12-12-repo-hardening.md`](../../../docs/designs/2026-12-12-repo-hardening.md), [`docs/designs/2026-12-12-repo-hardening-plan.md`](../../../docs/designs/2026-12-12-repo-hardening-plan.md).
- Skills: `plugins/magpie-repo-health/skills/hardening-audit/` (`repo-hardening-audit`; the profile and measure selection has shipped, its checks and `scripts/cloud/` are planned) and `plugins/magpie-repo-health/skills/hardening-apply/` (`repo-hardening-apply`; the file changes have shipped, the settings and cloud steps are planned).
- Catalogue and selection: `tools/repo-hardening/` (`catalogue.toml`, its validator, and `repo-hardening-select`).
- File recipes: `tools/repo-hardening/src/repo_hardening/apply_files.py` (`repo-hardening-apply-files`), tested against the fixture repositories under `tools/repo-hardening/tests/fixtures/repos/`.
- Cloud contract: `tools/repo-hardening/src/repo_hardening/cloud/contract.py`, with the shared recorded conformance scenarios and adapter harness under `tools/repo-hardening/tests/cloud/conformance/`.
- Planned configuration: the `repo_health.hardening` block in `plugins/magpie-setup/templates/repo-health-config.md`.
- Planned state: `repo-health-state.json` in the personal layer.
- Preflight suggestion: `plugins/magpie-setup/skills/setup/setup_preflight/repo_hardening.py` (the `repo-hardening-due` item, its `repo-hardening` section and the `record-suggestion` command), following `isolated-setup-update/preflight-proposal.md`.

## Behaviour & contract

- **Catalogue as data.**
  Every measure has a stable ID, a category, a title saying what it does, a check kind (repository files, GitHub API, external system), `applies_to` (`all` or `asf`), routes per management model and its origin.
  Each measure has a reference page in `plugins/magpie-repo-health/skills/hardening-audit/checks/<ID>.md` with its purpose, evidence by source, change routes and pitfalls.
  The catalogue hook uses `--pages-dir` to reject missing pages alongside duplicate IDs, missing routes, unknown zizmor audit names and ASF wording outside the ASF route of generic entries.
- **Management model.**
  `asf` only when `project.md` declares `organization: ASF`.
  Otherwise `self-admin` when `GET /repos/{owner}/{repo}` returns `permissions.admin: true`, else `delegated`; the check repeats on every run.
  Settings are always read from the GitHub API; under `asf`, `.asf.yaml` is also read as the declared state and differences are shown.
- **ASF scoping.**
  For repositories that are not ASF, `.asf.yaml` is not parsed, no `applies_to: asf` entry is evaluated or listed, and nothing mentions INFRA, `.asf.yaml`, ATR, Boxer or ASF mailing lists.
- **Read-only audit.**
  `repo-hardening-audit` writes only its state file.
  A missing permission yields UNKNOWN with the field to confirm, never a GAP.
- **Changes.**
  `repo-hardening-apply` writes local commits until the maintainer confirms push and PR.
  Under `self-admin` it shows the settings calls as one batch, applies them after the maintainer approves the batch, stops at the first failure and reads each setting back.
  Under `asf` it drafts INFRA tickets; under `delegated` it drafts a request on the channel the maintainer names.
  Cloud changes are drafted as infrastructure code and never applied.
- **Opt-outs.**
  Per measure or per category, with a required reason and an optional `until` date, in the committed project configuration; personal-layer opt-outs are marked as personal.
  Opted-out measures stay in the summary; an expired `until` turns them back into GAPs.
  Opt-outs of measures mapped to zizmor audits are mirrored into the zizmor configuration of `workflow-security-audit`.
- **Workflow evidence.**
  `workflow-security-audit --hardening-json` runs `repo-hardening-zizmor` on the local upstream checkout.
  It maps findings by `zizmor_audits` (including H-DP-01), retaining unmapped findings and checking `pull_request_target` even under an opt-out.
  Diagnostics supplement the file checks without producing duplicate measure results.
  A clean workflow scan cannot pass H-WF-01 without the default token permission from the API.
  A failed scan reports the error and retains usable findings.
- **Schedule and state.**
  `check_interval_days` (default 28, 0 turns it off) and a fingerprint of the hardening inputs decide when the preflight suggests the audit.
  The preflight suggests and never runs it.
  `last_checked_at`, `last_suggested_at`, the catalogue version, the fingerprint and per-measure results are kept in `repo-health-state.json`; only the date and counts may be shared in the repository, when `share_state` is on.
- **Cloud providers.**
  The provider-neutral contract for identity discovery, trust, static credentials, permissions, session limit, storage protection and last use, and its shared conformance suite, have shipped; adapters for AWS, Google Cloud and Azure remain planned and use read-only calls through vetted ops and the maintainer's read-only login.
  The contract evaluates H-CL-01 through H-CL-08 from normalized records; H-CL-09 through H-CL-12 remain with the configuration-as-code work in T20b.
  When normalized records cannot establish a gap, a measure is UNKNOWN with the fact to confirm; a definite gap in readable data takes precedence over that uncertainty.
  H-CL-02 resolves and compares expected numeric IDs only for subjects carrying those claims; a numeric-only customized subject without an expected repository ID is UNKNOWN, while absent, unreadable or invalid expected IDs do not affect default `repo:` subjects.
  H-CL-03 and H-CL-04 compare normalized action text case-insensitively.
  H-CL-03 makes only bare, service-wide and provider-wide role wildcards definite write gaps; other `*` and `?` patterns are UNKNOWN unless the adapter establishes `wildcard_write`.
  For H-CL-04, a no-deny provider considers only Allow grants and tests whether the unneeded action and grant patterns can match a common action; a provider with deny support receives coverage only from a matching unscoped Deny, normalized as an empty resource list or an exact `*` resource.
  H-CL-05 requires per-identity evidence that the cloud change was applied before the relying workflow: false is a GAP, while missing, unreadable or invalid evidence is UNKNOWN; definite duration gaps still win.
  A maximum passes only when `longest_job_seconds <= max_seconds <= max(longest_job_seconds, provider floor)`; AWS defaults to a 3600-second floor, and a maximum above the longest job is UNKNOWN when the provider has no configured floor, pending confirmation that the provider permits a lower lifetime.
  H-CL-06's lifecycle owner hint names the one configuration place for that storage target, not a global owner shared by all targets.
  H-CL-07 compares cloud identities with the identities current workflows log in as: false workflow-reference evidence is a GAP, true passes the identity check, and missing or unreadable evidence is UNKNOWN with a request to confirm that a workflow still logs in as the identity; identity last use remains supporting evidence only.
  Static credentials retain the time rule: last use before the cutoff is a GAP, while explicit `NeverUsed` is a GAP when created before the cutoff and passes when created on or after it; `NeverUsed` with missing, unreadable or invalid creation and `last_used=None` are UNKNOWN.
  H-CL-08 validates every actual and expected subject as a wildcard-free default or customized repository/environment subject before set equality can PASS; equal empty, malformed, wildcarded or wrong-repository sets are GAPs.
  Cloud checks are opt-in per provider; without a configured provider the cloud measures are asked as questions and the answers are kept with their date.
- **Cloud CLI access.**
  `aws`, `gcloud` and `az` run only through the `vetted-op-cloud` dispatcher: a closed catalogue of read operations, excluded from the sandbox, behind an `ask` rule, with a hook that refuses direct calls.
  Credentials live in dedicated folders under `~/.config/apache-magpie/cloud/` that the agent cannot read, and come from single sign-on (IAM Identity Center, `gcloud auth login` with service-account impersonation, `az login` through Entra ID) that the maintainer runs in their own terminal; key-based profiles are refused.
- **Cloud configuration as code.**
  Cloud changes are drafted as Terraform or OpenTofu (`cloud.iac.tool`), split into an access layer (federation, plan and apply identities, state backend) applied by an administrator through single sign-on, and a workload layer applied by CI.
  The workflow template plans in an environment with a required reviewer and applies the saved plan from the default branch through a second environment with required reviewers; plan and apply use separate identities, each trusting one environment through GitHub OIDC, pinned by subject and numeric repository and owner IDs where the provider allows.
  Magpie never runs `plan` or `apply`.
- **Secrets.**
  No part of the family reads, prints or sets a secret value.
- **Wording.**
  Skills, summaries and drafted PRs, tickets and requests describe what a measure does.

## Out of scope

- Changing cloud resources or applying infrastructure code.
- Running the audit unattended from the preflight; the optional CI template runs only the file checks and zizmor and opens nothing.
- Organisation-wide settings beyond the repository, except where a repository measure depends on them and the request says so.
- Re-implementing zizmor audits.

## Acceptance criteria

1. `repo-hardening-audit` and `repo-hardening-apply` validate under `skill-and-tool-validate` and ship eval suites.
2. The catalogue validator passes, and refuses ASF wording in `applies_to: all` entries.
3. A generic fixture repository that contains an `.asf.yaml` produces no ASF entry and no ASF wording; an ASF fixture produces every `applies_to: asf` entry.
4. Every cloud adapter passes the shared conformance suite with recorded fixtures.
5. Opt-outs with a reason appear as OPTED-OUT; an expired `until` appears as a GAP.
6. The cloud templates validate with Terraform and OpenTofu, their workflow passes zizmor, and their trust names one environment per identity.
7. `vetted-op-cloud` refuses unknown operations and key-based credentials, strips credential fields, and the hook refuses direct provider CLI calls; `isolated-setup-verify` checks the deny rules and the `ask` rule.
8. The preflight suggests the audit when the interval has passed or the fingerprint changed, records `last_suggested_at`, and never runs the audit.
9. Under `self-admin`, an applied batch is read back and a second audit shows the changed measures as PASS.

## Validation

```bash
uv run --project tools/spec-validator --group dev spec-validate
```

Once built:

```bash
uv run --project tools/skill-and-tool-validator --group dev skill-and-tool-validate
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/repo-hardening-audit/
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/repo-hardening-apply/
```

## Known gaps

- **Partly built.**
  The catalogue, the configuration block, the state file, the audit, the apply skill's file changes, and the provider-neutral cloud contract and conformance suite have shipped; the apply skill's settings and cloud steps, the cloud adapters and the eval suites are proposed, and the tasks and their dependencies are in the plan.
  <!-- gap-closes-when: path-exists:tools/skill-evals/evals/repo-hardening-apply -->
- **Open design questions.**
  One audit skill or one per category; whether a fingerprint change alone triggers a suggestion; the `share_state` default; batching of INFRA requests; whether the CI template ships first.
  <!-- gap-closes-when: none (narrative) -->
- **Related cleanups in the family.**
  `ci-runner-audit` ignores its config keys; `license-compliance-audit` key names differ from the template; `dependency-license-audit` lacks `requires_config`; several audits write to `/tmp`.
  <!-- gap-closes-when: none (narrative) -->
