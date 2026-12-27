<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Repo-health audit configuration](#repo-health-audit-configuration)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Repo-health audit configuration

Per-skill switches for the repo-health audit family. Copy this file into
your `<project-config>/` directory and fill in the `TODO` values. Skills
in this family (`ci-runner-audit`, `workflow-security-audit`,
`dependency-vulnerability-audit`, `license-compliance-audit`, `flaky-test-triage`, and
`dependency-license-audit`) read from this file at run time.

See `docs/repo-health/README.md` for a full description of each skill
and adopter-contract details.

---

```yaml
repo_health:

  # ---------------------------------------------------------------------------
  # ci-runner-audit — obsolete GitHub-hosted runner labels and macOS arch
  # mismatches.  Consumed by: ci-runner-audit (experimental).
  # ---------------------------------------------------------------------------
  ci_runner_audit:

    # Runner labels to flag as obsolete/retired, on top of the scanner's
    # built-in list of retired GitHub-hosted labels (ubuntu-20.04,
    # windows-2019, macos-13 and older). Each entry is passed to the scan
    # script as one --retired-label.
    # Override when: your project uses custom runners whose labels should also
    # be flagged (add them here).
    deprecated_runner_labels: []

    # Additional repositories to audit alongside project.md → upstream_repo.
    # Use `owner/repo` form. Leave empty to audit only upstream_repo.
    # TODO: add extra repos if needed, e.g. ["apache/foo-site", "apache/foo-client"]
    extra_repos: []

  # ---------------------------------------------------------------------------
  # workflow-security-audit — GitHub Actions security issues surfaced by
  # zizmor.  Consumed by: workflow-security-audit (experimental).
  # ---------------------------------------------------------------------------
  workflow_security_audit:

    # zizmor finding classes to enable. All four are on by default.
    # Remove a class to suppress that finding category for this project.
    # ASF default: all enabled (injection and fork-secrets are high-severity;
    # excessive-permissions and unpinned-actions are medium-severity).
    # Override when: the project intentionally uses floating action references
    # (e.g. in non-production automation) or has a justified write permission.
    enabled_rules:
      - injection            # untrusted event data interpolated into run: steps
      - excessive-permissions  # write-all or unneeded write scopes
      - unpinned-actions     # @tag or @branch references instead of SHA pins
      - fork-secrets         # secrets accessible from pull_request_target

    # Additional repositories to audit beyond project.md → upstream_repo.
    # TODO: add extra repos if needed, e.g. ["apache/foo-site"]
    extra_repos: []

  # ---------------------------------------------------------------------------
  # dependency-vulnerability-audit — known-vulnerability check on direct + transitive deps.
  # Consumed by: dependency-vulnerability-audit (experimental).
  # ---------------------------------------------------------------------------
  dependency_audit:

    # Dependency managers in use. Selects the audit tool adapter.
    # Allowed values: pip, npm, cargo, maven, gradle
    # TODO: set to your project's dependency managers, e.g. [pip] or [npm, pip]
    managers:
      - pip

    # Minimum severity level to include in the report.
    # Allowed values: low, medium, high, critical
    # Default: medium (suppress low-signal informational hits).
    min_severity: medium

  # ---------------------------------------------------------------------------
  # license-compliance-audit — SPDX header and NOTICE compliance check.
  # Consumed by: license-compliance-audit (experimental).
  # ---------------------------------------------------------------------------
  license_compliance_audit:

    # Required SPDX license expression for every source file under
    # source_paths. Must be a valid SPDX expression string.
    # TODO: set to your project's license, e.g. "Apache-2.0"
    required_spdx_expression: "TODO: Apache-2.0"

    # Source paths to audit for license headers (relative to upstream repo root).
    # TODO: set to your project's source directories, e.g. [src/, lib/]
    source_paths:
      - "TODO: src/"

    # Paths to skip — test fixtures, vendored code, generated files, etc.
    # TODO: add any paths that legitimately lack headers (or have different ones)
    skip_paths:
      - "TODO: tests/fixtures/"

  # ---------------------------------------------------------------------------
  # flaky-test-triage — intermittent test failure detection from CI run history.
  # Consumed by: flaky-test-triage (experimental).
  # ---------------------------------------------------------------------------
  flaky_test_triage:

    # Audit window in days. The skill scans CI run history over this period.
    # Default: 30 days (enough signal without fetching unbounded history).
    window_days: 30

    # Minimum failure-rate fraction to flag a job as candidate flaky.
    # A job that fails 10% of the time or more is flagged by default.
    # Override when: your project has a higher noise floor and 10% is too noisy.
    failure_rate_threshold: 0.10

    # Job-name glob patterns to include in the analysis.
    # Leave empty to analyse all jobs in the CI run.
    # TODO: narrow to the jobs most prone to flakiness if needed.
    include_patterns: []

    # Job-name glob patterns to exclude (known-always-failing or skipped jobs).
    # TODO: add patterns for jobs that are legitimately unstable but not flaky.
    exclude_patterns: []

  # ---------------------------------------------------------------------------
  # dependency-license-audit — license classification of direct + transitive
  # dependencies against a policy.  Consumed by: dependency-license-audit.
  # ---------------------------------------------------------------------------
  dependency_license_audit:

    # License policy model.
    #   asf       — apply the ASF three-category model (A allowed, B allowed
    #               in binary/convenience-binary form only, X forbidden).
    #   allowlist — allow only the SPDX expressions in allowed_licenses below.
    # Default: asf.
    policy: asf

    # Dependency managers to audit. Selects the license tool per manager.
    # Allowed values: pip, npm, cargo, maven, gradle, trivy (trivy covers
    # several ecosystems in one scan).
    # Default: [] (detect the managers from the repository layout).
    # A --manager argument given at run time overrides this list.
    managers: []

    # SPDX expressions always treated as allowed, regardless of policy.
    # Override when: your project permits additional permissive licenses.
    allowed_licenses:
      - Apache-2.0
      - MIT
      - BSD-2-Clause
      - BSD-3-Clause
      - ISC

    # SPDX expressions always treated as forbidden (ASF category X).
    # Override when: your project has an exception for a specific dependency.
    forbidden_licenses:
      - GPL-2.0-only
      - GPL-3.0-only
      - AGPL-3.0-only
      - LGPL-3.0-only

    # Audit transitive dependencies, not just direct ones. Default: true.
    include_transitive: true

    # How to treat a dependency whose license cannot be resolved.
    # Allowed values: flag (report as unknown), ignore.
    # Default: flag.
    unknown_license_action: flag

  # ---------------------------------------------------------------------------
  # hardening — repository hardening audit: who manages the repository,
  # how often the audit is suggested, opted-out measures, priorities and
  # the cloud providers CI uses.  Consumed by: repo-hardening-audit and
  # the shared preflight's scheduled suggestion.
  # Every key is optional; an absent key takes the default shown.
  # ---------------------------------------------------------------------------
  hardening:

    # Who can change the repository settings; the audit records the result
    # of its admin check here on every run.
    # Allowed values: asf, self-admin, delegated. Default: unset.
    #   asf        — project.md declares `organization: ASF`.
    #   self-admin — the maintainer has admin permission on the repository.
    #   delegated  — someone else (an organisation's admins, a platform team)
    #                manages the settings.
    management_model: null

    # Where requests for settings changes go under `asf` and `delegated`:
    # a ticket queue, a mailing list, a chat channel.
    # TODO: name the channel, e.g. "INFRA Jira" or "#platform-team".
    admin_contact: null

    # Days between scheduled suggestions to run the audit.
    # Default: 28. 0 turns the suggestion off.
    check_interval_days: 28

    # When true, the date of the last check and the PASS and GAP counts go
    # into .apache-magpie-overrides/repo-health-status.md in the next
    # hardening PR. Per-measure results always stay local. Default: false.
    share_state: false

    # Measures the project does not apply, keyed by measure ID.
    # `reason` is required; `until` (YYYY-MM-DD, optional) is the last day
    # the opt-out holds: after it the measure counts as a gap again.
    # A personal-layer copy of this file may add opt-outs for local runs
    # (marked as personal); it cannot remove these or change any other key.
    # Example:
    #   opt_out:
    #     H-BR-08:
    #       reason: "web-UI merges are common; revisit next year"
    #       until: 2027-06-30
    opt_out: {}

    # Owners' confirmations of measures the audit cannot read, keyed by
    # measure ID: only those the catalogue marks confirmable (H-CL-13 to
    # H-CL-15 when another team runs the logging, H-MN-06, H-MN-07).
    # `by` is the role or handle that confirmed it, never a credential;
    # `date` (YYYY-MM-DD) is required; `until` is optional, one year after
    # `date` by default. A confirmed UNKNOWN row shows as PASS (confirmed).
    # Counted only from this committed file: one in a personal-layer copy
    # is reported as not applied.
    # Example:
    #   confirm:
    #     H-MN-06:
    #       by: "enterprise-owners"
    #       date: 2026-12-22
    #       until: 2027-12-22
    confirm: {}

    # Whether the owning organization is on GitHub Enterprise Cloud, which
    # audit log streaming (H-MN-06, H-MN-07) needs. false: nothing to check.
    github_enterprise: null
    # user | organization: who owns the repository. user: H-MN-06 and
    # H-MN-07 have nothing to check, as a user account has no audit log to stream.
    owner_type: null

    # Whole categories the project does not apply, by prefix:
    # H-BR, H-WF, H-SC, H-CL, H-DP, H-RL, H-CC, H-MN, H-ASF.
    opt_out_categories: []

    # Moves a measure to another priority level, keyed by measure ID:
    # 1 (critical) to 5 (exemplary), or the level name.
    # A measure is hidden only by opting out, never by priority.
    # Example: {H-BR-08: standard}
    priority_overrides: {}

    # quiet | active | publishing | infrastructure: suggests the target level
    # (essential, standard, advanced, advanced). See docs/repo-health/hardening-levels.md.
    project_type: null
    # Only to aim above or below what project_type suggests: 1 to 5 or a level name.
    target_level: null
    # ASF only: rtc (review-then-commit) or ctr (commit-then-review); ctr lowers H-BR-01 and H-BR-06.
    review_policy: null

    # Whether CI reaches a cloud, and which, checked read-only through single sign-on.
    # Three states: leave `cloud` out and the audit asks once whether the project
    # uses a cloud; `cloud: none` records that it does not (and `cloud_answered`
    # the day you said so); a mapping of providers records the ones it does.
    # A provider left out is not checked; its measures are asked as questions.
    # Example (keep only the providers you use):
    #   cloud:
    #     iac:
    #       tool: opentofu                    # terraform | opentofu
    #       repository: "example/infra"       # where the cloud code lives
    #       access_path: "cloud/access"       # applied by an administrator
    #       workload_path: "cloud/workload"   # applied by the apply job
    #       environments: {plan: "cloud-plan", apply: "cloud-apply"}
    #     aws:
    #       accounts: ["123456789012"]        # quoted, 12 digits
    #       sso_profile: "magpie-audit"       # IAM Identity Center profile
    #       identities: []                    # CI roles beyond those discovered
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

    # Trusted publishing from signed release tags (H-RL-08 to H-RL-13), for
    # repo-hardening-apply-publish. The KEYS URL, the voted files and the build
    # command come from the release configuration, not from here.
    # `reviewers` are the release managers who approve an upload: two to six
    # GitHub logins, given by whoever configures the skills (for an ASF project
    # the apply skill proposes past release managers from the mail archive).
    # Example:
    #   publish:
    #     registry: pypi
    #     reviewers: ["alice", "bob"]
    #     release_tags: ["v*"]                    # tag patterns the upload deploys from
    #     tag_regex: "^v[0-9]+\\.[0-9]+\\.[0-9]+(rc[0-9]+)?$"
    #     environment: "pypi-publish"
    #     release_managers_team: "example-release-managers"   # a visible team, if one exists
    publish: null
```

Check the `hardening` block with `uv run --project <framework>/tools/repo-health-config repo-health-config hardening`.
It reads `.apache-magpie-overrides/repo-health-config.md` and the personal-layer copy, applies the defaults, and lists every invalid key and every opt-out whose `until` has passed.
