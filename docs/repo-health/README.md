<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Repository health](#repository-health)
  - [Install & first runs](#install--first-runs)
  - [Current skills](#current-skills)
    - [`audit-finding-fix` (experimental)](#audit-finding-fix-experimental)
    - [`ci-runner-audit` (experimental)](#ci-runner-audit-experimental)
    - [`workflow-security-audit` (experimental)](#workflow-security-audit-experimental)
    - [`workflow-optimization` (experimental)](#workflow-optimization-experimental)
    - [`dependency-vulnerability-audit` (experimental)](#dependency-vulnerability-audit-experimental)
    - [`license-compliance-audit` (experimental)](#license-compliance-audit-experimental)
    - [`flaky-test-triage` (experimental)](#flaky-test-triage-experimental)
    - [`dependency-license-audit` (experimental)](#dependency-license-audit-experimental)
    - [`hardening-audit` (experimental)](#hardening-audit-experimental)
    - [`hardening-apply` (experimental)](#hardening-apply-experimental)
    - [`hardening-guide` (experimental)](#hardening-guide-experimental)
  - [Status](#status)
  - [Adopter contract](#adopter-contract)
  - [Cross-references](#cross-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<a id="repo-health-audits--family-overview"></a>
<a id="repository-maintenance"></a>
# Repository health

> **Scope.** Works on any project, ASF or not — no
> Apache-Software-Foundation-specific assumptions baked in.

Agent-assisted audits and fixes that address repository health signals
a human would otherwise have to detect by hand: runner label obsolescence,
Actions workflow security issues, stale or vulnerable dependencies,
license/NOTICE drift, flaky-test patterns, wasted CI runner capacity, and
repository hardening against a catalogue of branch, workflow, secret, cloud,
dependency, release, disclosure and monitoring measures. Every skill in this family
produces a human-readable report and proposes remedies. The
`audit-finding-fix` skill can then prepare a fix for a selected finding,
and `hardening-apply` drafts or applies the changes the hardening audit
surfaced. The maintainer reviews and confirms every mutation.

The family lives under `mode: Triage` in the framework taxonomy — the same
classify-and-propose discipline the security and PR-management triage skills
follow. See [`docs/modes.md` § Triage](../modes.md#triage).

---

> [!TIP]
> **Why this family**
> - Read-only audits that find what CI does not: unmaintained dependencies, unsafe workflow triggers, licence gaps
> - Flakes separated from real regressions, so the regression hiding among them gets found
> - Findings first, fixes second — the audit never edits a workflow or opens a PR on its own

## Install & first runs

[Install & first runs](install.md) has the install command for this family,
the files to configure before the first run, and the skills to try first.

## Current skills

### `audit-finding-fix` (experimental)

Takes a single audit finding (from `ci-runner-audit`,
`workflow-security-audit`, `dependency-vulnerability-audit`, or
`license-compliance-audit`) and drafts a targeted fix PR: code change,
commit message, and PR description. The fix addresses exactly one finding
and includes a regression check where applicable.

Drafts only; the human committer reviews and pushes. Never modifies files
or opens PRs without explicit maintainer confirmation.

**Adopter contract**: reads `<project-config>/repo-health-config.md`
(`audit_finding_fix.pr_template`) for the PR description template and
branch-naming convention.

---

### `ci-runner-audit` (experimental)

Reads every GitHub Actions workflow file across one repo, a named set, one
Apache project's repos, or the full Apache GitHub org and surfaces two
classes of issue:

1. **Obsolete runner labels** — `ubuntu-18.04`, `ubuntu-20.04`, `windows-2019`,
   and other GitHub-deprecated hosted-runner label strings that silently fall
   back to a later image or will soon break.
2. **macOS architecture mismatches** — a workflow step targeting an `arm64`
   macOS runner that invokes an `x86_64`-only tool or vice versa.

Output is a markdown audit report grouped by repo and by issue class.
Read-only; no workflow files are modified.

**Adopter contract**: reads `<project-config>/repo-health-config.md`
(`ci_runner_audit`) for extra runner labels to flag on top of the built-in
list and for repositories to audit alongside the upstream repository.

---

### `workflow-security-audit` (experimental)

Runs [`zizmor`](https://woodruffw.github.io/zizmor/) — the GitHub Actions
security scanner used in the framework's CI —
across one repository, an explicit repository set, or a whole GitHub org and
surfaces findings for human review.

Finding classes surfaced:

- **Injection vulnerabilities** — `run:` steps consuming
  `${{ github.event.* }}` or `${{ github.head_ref }}` in untrusted contexts.
- **Excessive permissions** — `permissions: write-all` or unnecessary `write`
  scopes at the workflow or job level.
- **Unpinned external actions** — floating `@main`, `@master`, or tag-only
  references instead of a commit SHA.
- **Self-hosted runner fork-secret leaks** — secrets reachable from PRs
  submitted by fork contributors via self-hosted runners.

Output is a grouped, prioritised finding report. Read-only; the skill never
edits workflow files, opens PRs, or posts comments.

**Adopter contract**: reads `<project-config>/repo-health-config.md`
(`workflow_security_audit.enabled_rules`) to select which rule classes to
enable. All classes are enabled by default.

For the adopting project's upstream, add `--hardening-json` to get [offline workflow evidence](../../tools/repo-hardening/README.md#workflow-evidence) by catalogue ID.
The generated zizmor configuration honours active hardening opt-outs.
Every `pull_request_target` trigger still appears in the report.

---

### `workflow-optimization` (experimental)

Reviews one repository's GitHub Actions workflows and seven days of run
history against the practices on the ASF Infra page
[Optimizing GitHub Actions workflows](https://infra.apache.org/github-actions-optimization.html),
which is the skill's source of truth.

It looks for what costs runner capacity without adding coverage: setup
failures that burn retries, duplicate post-merge and merge-queue runs, many
one-minute jobs each waiting for its own runner, toolchain matrices run on
every PR instead of a scheduled canary, missing timeouts and cancellation,
jobs that fit `ubuntu-slim`, and Dependabot noise. Every finding carries a
`file:line` and the run numbers behind it.

Output is a prioritised plan (P0 broken, P1 fewer jobs per PR, P2 hygiene,
P3 needs community agreement) with an estimated saving and a suggested split
into pull requests. Read-only; the skill never edits workflow files, opens
PRs, or posts comments.

**Adopter contract**: none — no `<project-config>` file is read. ASF-only
checks (`.asf.yaml`, the GitHub Actions Policy, `creation_cap`) are skipped
for repositories outside the ASF.

---

<a id="dependency-audit-experimental"></a>
### `dependency-vulnerability-audit` (experimental)

Detects the project's dependency manager(s), runs the appropriate audit
tool (`pip-audit`, `npm audit`, `cargo audit`, or `trivy`), and surfaces
patchable vulnerability findings grouped by severity for maintainer triage.

- Works against one repository (`--repo owner/name`) or a local checkout
  (`--path /path/to/checkout`).
- Differentiates CVE-rated vulnerabilities (those with a CVE ID) from
  advisory-only findings.
- Proposes one upgrade per affected dependency; never modifies manifests,
  lock files, or opens update PRs autonomously.

**Adopter contract**: reads `<project-config>/repo-health-config.md`
(`dependency_audit.managers`) to select the dependency manager adapter(s).

---

### `license-compliance-audit` (experimental)

Verify that:

1. Every source file under a configured path carries the project's required
   SPDX-License-Identifier header line.
2. The `LICENSE` file matches the declared SPDX expression.
3. The `NOTICE` file lists every bundled dependency that its license
   requires to appear in attribution notices.

Surfaces discrepancies as a structured report (file path, issue class,
suggested correction) without modifying any file.

**Adopter contract**: reads `<project-config>/repo-health-config.md` for
the required SPDX expression and which source paths to audit.

### `flaky-test-triage` (experimental)

Parse GitHub Actions run history for a named repo over a configurable window,
compute per-job failure rates (differentiating consistent failures from
intermittent ones), and produce a prioritised triage list: jobs failing
above a configurable threshold that are likely flaky rather than
deterministically broken.

Signals used: run outcome (`success` / `failure`), re-run count on the same
SHA, job-name patterns across runs. No test code is modified.

**Adopter contract**: reads `<project-config>/repo-health-config.md` for
the audit window, the failure-rate threshold, and which test-name patterns
to include or exclude.

### `dependency-license-audit` (experimental)

Resolve the license of every direct and transitive dependency and classify
each against the project's license policy. This is distinct from the two
existing skills: `license-compliance-audit` checks the project's own
LICENSE, NOTICE, and SPDX headers (and excludes vendored code), and
`dependency-vulnerability-audit` checks dependencies for known vulnerabilities, not
license terms. Neither audits the licenses of the dependency tree.

Checks performed:

1. Detect the dependency manager(s) (reusing `dependency-vulnerability-audit`'s detection)
   and enumerate direct and transitive dependencies.
2. Resolve each dependency's declared license from ecosystem metadata
   (`pip-licenses` / PyPI, `license-checker` for npm, `cargo-deny` or
   `cargo license` for Rust, or `trivy` license scanning for multi-language).
3. Classify each result against a configured policy. The default ASF policy
   applies the three-category model: category A allowed, category B allowed in
   binary/convenience-binary form only (not in source releases), category X
   (copyleft such as GPL / AGPL / LGPL, and non-commercial terms) forbidden. Dependencies whose license
   cannot be resolved are reported as unknown.

Surfaces incompatible, forbidden, and unknown-license dependencies as a
grouped report with a proposed remedy per finding (replace, remove, or
request a relicense). Read-only; never edits a manifest or lock file.

**Adopter contract**: reads `<project-config>/repo-health-config.md`
(`dependency_license_audit`) for the dependency managers, the policy model, explicit allow / forbid
lists, whether to include transitive dependencies, and how to treat
unknown-license dependencies.

**Note — optional dependencies are out of scope, and that is usually fine.**
The scan reports the resolved/installed dependency graph, so optional extras
and feature-gated dependencies (Python extras, npm `optionalDependencies` /
`peerDependencies`, Cargo features, Gradle `compileOnly` and feature variants,
Maven `provided`-scope deps) are not covered unless enabled at scan time. For
ASF adopters this is by design rather than a gap: a Category X dependency is
prohibited only when it is *distributed* in ASF source or a convenience
binary. An optional, non-distributed Category X dependency that merely
supports an optional feature (or a build-time-only tool) is explicitly
permitted, so the default scan already covers what the policy cares about. If
a maintainer wants the full dependency inventory regardless of distribution,
enable all extras and features (for example `uv sync --all-extras
--all-groups`, `cargo license --all-features`) or audit a full-universe lock
file. See the "may not be distributed" guidance in the ASF resolved-licenses
policy: <https://www.apache.org/legal/resolved.html>.

---

<a id="repo-hardening-audit-experimental"></a>
### `hardening-audit` (experimental)

Checks how a GitHub repository is set up against the repository-hardening catalogue
([design](../designs/2026-12-12-repo-hardening.md), [tracking issue](https://github.com/apache/magpie/issues/2885), [spec](../../tools/spec-loop/specs/repo-hardening.md)).
Every run picks the management profile first: `asf` only when `project.md` declares `organization: ASF`, otherwise `self-admin` or `delegated` from the GitHub API admin check.
It then filters the catalogue by `applies_to`, so a repository that is not ASF never sees an ASF-only measure.
Every measure has a priority level from `critical` to `exemplary`, and the project type (`quiet`, `active`, `publishing`, `infrastructure`) suggests how far to go:
[Hardening levels](hardening-levels.md) explains both and how to choose.

The file checks read the local checkout through `repo-hardening-check-files` ([tool](../../tools/repo-hardening/README.md#file-checks)), the GitHub settings checks read saved vetted-ops reads through `repo-hardening-check-api` ([tool](../../tools/repo-hardening/README.md#api-checks)), and the cloud evaluator decides the cloud measures from the provider-neutral contract and adapters, which read through `vetted-op-cloud` ([tool](../../tools/repo-hardening/README.md#cloud-contract)); the audit does not run it yet (see the known limits below).
`workflow-security-audit --hardening-json` supplies the zizmor workflow evidence.
`repo-hardening-report` combines the results with opt-outs and priorities, prints the summary and the requests grouped by recipient, and records the run in `repo-health-state.json` ([tool](../../tools/repo-hardening/README.md#results-summary-and-state)).
The shared pre-flight suggests the next audit when the interval or the hardening fingerprint calls for one, and the optional CI template runs the file checks and zizmor weekly without opening anything.
The cloud step ([tool](../../tools/repo-hardening/README.md#cloud-audit-step)) runs after the API checks.
When the configuration does not say whether CI uses a cloud, the audit asks once which providers it logs in to, quoting the cloud login steps it found in the workflows, and a recorded `none` that a workflow contradicts leaves the cloud rows UNKNOWN.
For a provider the maintainer names and the configuration lacks, the guided setup drafts its configuration block and the vetted-ops `[cloud.<provider>]` table with the grants the audit needs, then hands over numbered steps for the policy edit, `vetted-op-approve` and the login ([login guide](cloud-login.md)).
The audit never edits the vetted-ops policy, never approves it and never logs in; its only configuration write is the `cloud` and `cloud_answered` keys of `repo-health-config.md`, after the maintainer confirms the diff, and it never commits.
The reads then run in rounds per provider and scope: `repo-hardening-cloud plan` lists the reads still needed from what this run has saved, counted per operation, the maintainer confirms one `vetted-op-cloud batch` call per round, and `repo-hardening-cloud evaluate` turns the saved reads into rows for the combined report.
The plan holds no read the vetted-ops policy would refuse; such a read is UNKNOWN naming the policy line, so one unlisted log bucket or storage account never refuses a whole round.
Rounds saved by an earlier audit run do not count.
Anything the reads and the workflows do not establish is UNKNOWN.
Read-only: it changes no file, setting or configuration, and reads, prints and sets no secret value.

The audit-logging measures check that cloud administrative, secret and key operations are recorded into storage CI cannot change (H-CL-13 to H-CL-15),
and that the GitHub organization audit log is streamed out of GitHub (H-MN-06, H-MN-07).
Where another team runs the cloud logging, the cloud evaluator decides UNKNOWN with that owner named; a CI permission inside the project that can stop, narrow or redirect the logging is still a GAP.
The GitHub streaming settings cannot be read, so their owner confirms them.
A maintainer records an owner's confirmation in the `confirm` map of the committed configuration, and the audit then shows the row as PASS (confirmed) until the confirmation lapses;
a confirmation in the personal layer is listed as not applied.
`github_enterprise: false` or `owner_type: user` makes the streaming measures report nothing to check.

Known limits of the cloud audit-logging reads:

- A step the audit cannot establish stays UNKNOWN, never PASS or GAP: a read that was refused or never ran, a read plan that did not converge, and an identity, environment or timeout a workflow names with an expression.
- A Key Vault not listed in `cloud.azure.key_vaults` (and in the policy's `[cloud.azure] key_vaults`) is not read, so the secret-and-key part of H-CL-14 on Azure is UNKNOWN for it.
- An AWS trail that delivers to a bucket in another account is UNKNOWN with no owner named.
- The audit reads only the log storage the vetted-ops policy lists: the AWS trail's bucket in `[cloud.aws] buckets`, the Azure log storage account in `[cloud.azure] storage_accounts`; an unlisted one is UNKNOWN naming that policy line.
  The log storage goes in the policy only, not in the configuration's `storage`, which lists the publishing targets.
- On AWS the audit reads the bucket policy of the trail's log bucket only, not of the buckets it publishes to: a statement that lets a CI identity delete objects, change the bucket policy or change the lifecycle rules is a GAP, no policy adds no grant, and an unreadable one is UNKNOWN.
- On Google Cloud the audit reads the organization and folder IAM policies, each log or storage bucket's IAM policy and the service account credential lifetime constraint itself.
  The lifetime read needs the impersonated service account to be able to read organization policy (`orgpolicy.policy.get`); without it, or for a constraint shape the audit does not recognise (including the v2 `spec.rules` form), the lifetime is UNKNOWN.
  A bucket whose IAM policy cannot be read leaves UNKNOWN only the checks that use that bucket.
- On Google Cloud the CI-permission checks map a fixed list of predefined roles to the permissions that can disable the logging.
  A custom role is UNKNOWN, and other predefined roles that hold those permissions, such as folder-level IAM roles, are not recognised yet.
- On Azure the role-assignment read includes assignments inherited from management groups, so a CI role assigned above the subscription counts; the CI-permission checks still map only a fixed list of built-in roles, and a custom role is UNKNOWN.

Under `asf`, `.asf.yaml` is read as the declared state beside the GitHub API and differences are listed on H-ASF-03.
The [`.asf.yaml` capability table](../designs/2026-12-12-repo-hardening.md#what-asfyaml-manages) lists what `.asf.yaml` can express and what goes through an INFRA ticket instead; the design's [catalogue](../designs/2026-12-12-repo-hardening.md#catalogue) links the per-measure check pages.

**Adopter contract**: reads `<project-config>/repo-health-config.md`
(`repo_health.hardening`) for the recorded management model, opt-outs, owners' confirmations, priorities, `github_enterprise`, `owner_type` and configured cloud providers,
and `<project-config>/project.md` for `organization` and `<upstream>`.
The admin check runs through the `repo-viewer-permissions` vetted-ops read under the `repo-hardening-audit` caller, and cloud reads use the `repo-hardening-audit` caller's cloud grant.

---

<a id="repo-hardening-apply-experimental"></a>
### `hardening-apply` (experimental)

Turns the GAP measures of a `repo-hardening-audit` summary into changes, following the route of the management profile.

- **File changes.** For the measures that live in files it edits the workflows, `dependabot.yml`, `CODEOWNERS`, `SECURITY.md`, and `.asf.yaml` under the `asf` profile, through the recipes of `repo-hardening-apply-files` ([tool](../../tools/repo-hardening/README.md#file-recipes)).
  It shows the full diff first, writes the files and makes one local commit through `vetted-op-git` after the user approves, and drafts the pull request title and body for the user to confirm before anything is pushed.
  Under `asf`, after an `.asf.yaml` change merges, it reminds the user to check the commits@ list for the tooling's error mail.
- **Repository settings.** Through `repo-hardening-apply-settings` ([tool](../../tools/repo-hardening/README.md#settings-changes)), under `self-admin` it turns API-routed gaps into an ordered plan of vetted writes and read-backs, shown in full and confirmed once, then run one command at a time with the first failure stopping the run.
  Under `asf` it drafts one INFRA ticket per measure group, and under `delegated` one request per recipient and measure group on the channel in `admin_contact`; the user files or sends them.
- **Cloud configuration templates and drafts.** It ships [Terraform and OpenTofu access and workload templates](../../plugins/magpie-repo-health/skills/hardening-apply/templates/cloud/README.md) with a reviewed plan-and-apply workflow and drafts the provider recipes for each H-CL gap through `repo-hardening-apply-cloud` ([tool](../../tools/repo-hardening/README.md)).
  Each draft is marked as the access or workload layer with the apply order: an administrator applies the access layer through single sign-on first, then the reviewed workflow applies the workload layer.
  Magpie never runs `terraform` or `tofu plan` or `apply`, and the cloud drafts follow the same confirmed commit and pull-request steps as file changes.

**Adopter contract**: reads the audit summary of the same session, `<project-config>/project.md` for `<upstream>`, and `<project-config>/repo-health-config.md` for `repo_health.hardening.cloud` (provider, tool, paths and environments); the settings and git steps run under the `repo-hardening-apply` caller.

---

<a id="repo-hardening-guide-experimental"></a>
### `hardening-guide` (experimental)

Walks a maintainer through hardening one measure at a time, at the depth of explanation they choose, and hands the chosen measures to `hardening-apply`.
It asks how much the maintainer wants explained, works out the project type and target level, runs the audit, plans the open measures by priority, and for each one explains what it protects, what skipping it risks and what can break when it is turned on.
It can be paused at any question and resumed in a later session, in any agent: the session is the `hardening_guide` block of `repo-health-state.json`, kept through `repo-hardening-guide` ([tool](../../tools/repo-hardening/README.md#guided-sessions)), and a resumed plan is reconciled with a fresh audit first.
Use it when `hardening-audit`'s table is too much at once; [Hardening guide](hardening-guide.md) says when to use which and how pausing works.
It changes nothing itself: every change goes through `hardening-apply` with that skill's confirmations.

**Adopter contract**: the same as `hardening-audit` and `hardening-apply`, through the skills it runs; it adds no configuration of its own.

---

## Status

**Experimental.** All skills shipped. No adopter-pilot evaluation
has run end-to-end yet; shape may change between framework versions.

To provide pilot feedback, copy
[`docs/pilot-report-template.md`](../pilot-report-template.md) into your
project notes, fill in each section, and optionally validate the filled-in
report with:

```bash
uv run --project tools/pilot-report-validator pilot-report-validate <your-report.md>
```

## Adopter contract

The shape of `repo-health-config.md`, which the table under
[*Before the first run*](install.md#before-the-first-run) links:

```yaml
repo_health:
  ci_runner_audit:
    # Runner labels to flag on top of the built-in retired-label list.
    deprecated_runner_labels: []
    # Repos to audit alongside upstream_repo; leave empty to audit only it.
    extra_repos: []

  workflow_security_audit:
    # zizmor rule classes to enable (all enabled by default).
    enabled_rules: [injection, excessive-permissions, unpinned-actions, fork-secrets]

  dependency_audit:
    # Dependency manager(s) in use. Selects the audit tool adapter.
    # Allowed values: pip, npm, cargo, maven, gradle
    managers: [pip]

  license_compliance_audit:
    # Required SPDX expression for all source files.
    required_spdx_expression: "Apache-2.0"
    # Source paths to audit (relative to upstream repo root).
    source_paths: [src/, lib/]
    # Paths to skip (test fixtures, vendored code, etc.).
    skip_paths: [tests/fixtures/, vendor/]

  flaky_test_triage:
    # Audit window in days.
    window_days: 30
    # Minimum failure rate (fraction) to flag a test as candidate flaky.
    failure_rate_threshold: 0.1

  dependency_license_audit:
    # License policy model: "asf" applies the ASF category A/B/X model;
    # "allowlist" uses allowed_licenses only.
    policy: asf
    # Dependency manager(s) to audit; empty detects them from the layout.
    # Allowed values: pip, npm, cargo, maven, gradle, trivy
    managers: []
    # SPDX expressions always allowed, regardless of policy.
    allowed_licenses: [Apache-2.0, MIT, BSD-2-Clause, BSD-3-Clause, ISC]
    # SPDX expressions always forbidden (category X).
    forbidden_licenses: [GPL-2.0-only, GPL-3.0-only, AGPL-3.0-only, LGPL-3.0-only]
    # Include transitive dependencies (default true).
    include_transitive: true
    # What to do when a dependency's license cannot be resolved: flag | ignore.
    unknown_license_action: flag

  hardening:
    # asf | self-admin | delegated; the audit records the admin check here.
    management_model: null
    # Where INFRA tickets and delegated requests go.
    admin_contact: null
    # Days between scheduled pre-flight suggestions; 0 turns them off.
    check_interval_days: 28
    # Share only the date and PASS/GAP counts in the next hardening PR.
    share_state: false
    # Opt-outs require a reason and may carry an until date (YYYY-MM-DD).
    opt_out: {}
    # Owners' confirmations of confirmable measures: {by, date, until}; committed copy only.
    # Example: {H-MN-06: {by: "enterprise-owners", date: 2026-12-22}}
    confirm: {}
    # false: no GitHub Enterprise Cloud, so H-MN-06 and H-MN-07 have nothing to check.
    github_enterprise: null
    # user | organization; user: H-MN-06 and H-MN-07 have nothing to check.
    owner_type: null
    opt_out_categories: []
    priority_overrides: {}
    # quiet | active | publishing | infrastructure: suggests the target level.
    project_type: null
    # Only to aim above or below what project_type suggests: 1 to 5 or a level name.
    target_level: null
    # ASF only: rtc (review-then-commit) or ctr (commit-then-review); ctr lowers H-BR-01 and H-BR-06.
    review_policy: null
    # Whether CI reaches a cloud, and which, checked read-only through single sign-on.
    # Leave `cloud` out and the audit asks once whether the project
    # uses a cloud; `cloud: none` records that it does not (and `cloud_answered`
    # the day you said so); a mapping of providers records the ones it does.
    # Example:
    #   cloud:
    #     iac:
    #       tool: opentofu                    # terraform | opentofu
    #       repository: "example/infra"
    #       access_path: "cloud/access"
    #       workload_path: "cloud/workload"
    #       environments: {plan: "cloud-plan", apply: "cloud-apply"}
    #     aws:
    #       accounts: ["123456789012"]
    #       sso_profile: "magpie-audit"
    #       identities: []
    #       storage: ["s3://example-docs-live"]
    #       iam_users:                        # CI identity -> its IAM user names
    #         ci-release: ["ci-bot"]
    #     gcp:
    #       projects: ["example-project"]
    #       impersonate: "magpie-audit@example-project.iam.gserviceaccount.com"
    #       identities: []
    #       storage: ["gs://example-docs-live"]
    #     azure:
    #       subscriptions: ["00000000-0000-0000-0000-000000000000"]
    #       tenant: "00000000-0000-0000-0000-000000000000"
    #       identities:                       # a client ID, or a mapping read through the catalogue
    #         - {client_id: "00000000-0000-0000-0000-000000000000", kind: app}
    #         - {name: "ci-identity", kind: managed-identity, resource_group: "rg-ci"}
    #       storage: ["https://exampledocs.blob.core.windows.net/live"]
    #       key_vaults:                       # resource IDs, also in the policy's [cloud.azure] key_vaults
    #         - "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-security/providers/Microsoft.KeyVault/vaults/example-kv"

    # Or, when CI reaches no cloud (the day you answered, YYYY-MM-DD):
    # cloud: none
    # cloud_answered: 2026-12-23
```

The hardening block is loaded and validated by `repo-health-config hardening`; its full commented template is in [`repo-health-config.md`](../../plugins/magpie-setup/templates/repo-health-config.md).

---

## Cross-references

- [Single sign-on access for the cloud CLIs](cloud-login.md) — the login guide
  for AWS, Google Cloud and Azure, and what `vetted-op-cloud` refuses.
- [`docs/modes.md` § Triage](../modes.md#triage) — mode taxonomy; repo-health
  skills are listed in the Triage table.
- [`tools/spec-loop/specs/repo-health-family.md`](../../tools/spec-loop/specs/repo-health-family.md)
  — functional spec: acceptance criteria, validation commands, and known gaps.
- [`tools/spec-loop/specs/triage-mode.md`](../../tools/spec-loop/specs/triage-mode.md)
  — parent spec that identified the family gap.
