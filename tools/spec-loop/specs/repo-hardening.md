<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Repository hardening
status: proposed
kind: feature
mode: Triage
source: >
  Design docs/designs/2026-12-12-repo-hardening.md; the task list is apache/magpie#2885.
  Audit logging and owners' confirmations: docs/designs/2026-12-22-audit-log-hardening.md.
  The cloud step: docs/designs/2026-12-23-cloud-audit-wiring.md.
  Extends repo-health-family.md with a catalogue of repository-setup measures,
  a read-only audit, a drafting skill, a scheduled suggestion and per-measure opt-outs.
acceptance:
  - repo-hardening-audit writes nothing but its state file and, after confirmation and never committed, the `cloud` and `cloud_answered` keys of `repo-health-config.md`.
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

- Design: [`docs/designs/2026-12-12-repo-hardening.md`](../../../docs/designs/2026-12-12-repo-hardening.md); the task list is the umbrella issue [apache/magpie#2885](https://github.com/apache/magpie/issues/2885).
- Skills: `plugins/magpie-repo-health/skills/hardening-audit/` (`repo-hardening-audit`: configuration, selection, file checks, API checks, the cloud step for AWS, Google Cloud and Azure and the combined report have shipped) and `plugins/magpie-repo-health/skills/hardening-apply/` (`repo-hardening-apply`: the file changes, settings step, cloud configuration templates under `templates/cloud/` and cloud draft recipes under `recipes/cloud/` have shipped).
- Catalogue, selection and checks: `tools/repo-hardening/` (`catalogue.toml`, its validator, `repo-hardening-select`, `repo-hardening-check-files` (#2934), `repo-hardening-check-api` (#2933), `repo-hardening-report` (#2935) and `repo-hardening-apply-settings` (#2943), with `templates/infra-ticket.tmpl` and `templates/admin-request.tmpl`).
  `yaml_subset.py` is the single standard-library reader for workflow, Dependabot, hook and `.asf.yaml` files (#2938).
- File recipes: `tools/repo-hardening/src/repo_hardening/apply_files.py` (`repo-hardening-apply-files`), tested against the fixture repositories under `tools/repo-hardening/tests/fixtures/repos/`.
- Cloud draft recipes: `tools/repo-hardening/src/repo_hardening/apply_cloud.py` (`repo-hardening-apply-cloud`) and `plugins/magpie-repo-health/skills/hardening-apply/recipes/cloud/`, tested against the shared conformance scenarios under `tools/repo-hardening/tests/cloud/`.
- Publish drafts: `tools/repo-hardening/src/repo_hardening/apply_publish.py` (`repo-hardening-apply-publish`), `plugins/magpie-repo-health/skills/hardening-apply/recipes/publish/` and `templates/publish/`; the skill step is `hardening-apply/publish-drafts.md`.
- Cloud contract: `tools/repo-hardening/src/repo_hardening/cloud/contract.py`, with the shared recorded conformance scenarios and adapter harness under `tools/repo-hardening/tests/cloud/conformance/`.
- Cloud adapters: `cloud/aws.py` (#2969), `cloud/gcp.py` and `cloud/azure.py` (#2970) in the same package, each with recorded fixtures under `tools/repo-hardening/tests/cloud/fixtures/<provider>/`.
- Family documentation: the hardening sections, the `repo_health.hardening` block of the adopter contract and the `.asf.yaml` routes in `docs/repo-health/README.md`, `docs/repo-health/hardening-levels.md`, and the `.asf.yaml` capability table beside the design's catalogue (#3069).
- Configuration: the `repo_health.hardening` block in `plugins/magpie-setup/templates/repo-health-config.md`, loaded and validated by `tools/repo-health-config/` (`repo-health-config hardening`, exit 1 on errors); a personal-layer copy may only add opt-outs, marked personal (#2917).
- State: `repo-health-state.json` in the checkout's personal layer, next to `reconciled.json`, written by `repo-hardening-report` through `setup_preflight.repo_health_state`, loaded from the framework's `plugins/magpie-setup/skills/setup`, else from the per-user `~/.cache/apache-magpie/preflight` of a marketplace install (this project's copy under `projects/<key>/` when its `root-id` matches, then the shared one), or from `--preflight-dir` (atomic write, mode `0600`, listed in `BOOKKEEPING` so it never makes a layer look configured; #2919, #2935).
- Cloud login guides: `docs/repo-health/cloud-login.md` (per provider, #2928), `docs/setup/aws-identity-center-access.md` (administrator side: Identity Center permission sets, `aws-vault`, the read-only `aws-ro` wrapper, #2960) and `docs/setup/aws-access-guide.md` (maintainer walkthrough, #2961).
- Preflight suggestion: `plugins/magpie-setup/skills/setup/setup_preflight/repo_hardening.py` (the `repo-hardening-due` item, its `repo-hardening` section and the `record-suggestion` command), following `isolated-setup-update/preflight-proposal.md`.
- Guide: `plugins/magpie-repo-health/skills/hardening-guide/` (`repo-hardening-guide`; `SKILL.md`, `walk.md`, `pause-and-resume.md` and the teaching pages under `learn/`: the glossary, `why-harden.md`, `where-progress-is-saved.md` and one page per category), the `repo-hardening-guide` command in `tools/repo-hardening/` (`guide.py`), and the docs page `docs/repo-health/hardening-guide.md`; design in [`docs/designs/2026-12-21-hardening-guide.md`](../../../docs/designs/2026-12-21-hardening-guide.md).
- Guide state: the `hardening_guide` top-level block of `repo-health-state.json`, validated by `setup_preflight/repo_health_state.py` and written through the same atomic writer as the audit's block.
- Eval suites: `tools/skill-evals/evals/repo-hardening-audit/`, `tools/skill-evals/evals/repo-hardening-apply/` and `tools/skill-evals/evals/repo-hardening-guide/`.

## Behaviour & contract

- **Catalogue as data.**
  Every measure has a stable ID, a category, a title saying what it does, a check kind (repository files, GitHub API, external system), `applies_to` (`all` or `asf`), routes per management model and its origin.
  Each measure has a reference page in `plugins/magpie-repo-health/skills/hardening-audit/checks/<ID>.md` with its purpose, evidence by source, change routes and pitfalls.
  The design lists every measure as one line grouped by what it protects, each ID linking to its check page; `test_catalogue` holds the list and the links to the catalogue (#3023).
  A retired measure keeps its ID out of use and the others keep their numbers: H-ASF-02 was retired because `github.oidc_subject` in `.asf.yaml` works, so no check or recipe flags or removes it (#3076).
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
  `repo-hardening-check-files` checks every selected measure whose owner (the first `check_kind`, with H-ASF-03 moved to the API) is the file checks, against a local checkout (#2934).
  It reads regular files only: no symbolic links, FIFOs or devices, nothing above 2 MiB, nothing executed.
  A passing file part of a measure that also has an API or external part is UNKNOWN with the setting to confirm.
  `repo-hardening-check-api` makes no network call: it evaluates reads saved with `vetted-op-read --caller repo-hardening-audit --save` (#2933).
  While reads are missing it writes nothing and exits 3 with a `needs` list of `{op, args, save}`.
  A failed read is UNKNOWN; for `branch-protection-get` and `dependabot-alerts-status` it counts as off only when the viewer is known to be an admin.
  Under `asf`, H-ASF-03 lists each difference between the `github` keys `.asf.yaml` declares and the live settings.
  The registry-upload measures H-RL-08 to H-RL-13 look only at jobs that upload to a package registry (a registry publish action, or `twine upload`, `uv publish`, `npm publish`, `cargo publish` and the like); a repository with none passes them.
  The file checks look for the tag signature check against imported keys (H-RL-09), a start workflow that dispatches the upload and the upload's read of the starting run (H-RL-10), `id-token: write` only on upload jobs that do not build (H-RL-12), and the signature, checksum and byte-for-byte checks of the voted artefacts (H-RL-13).
  The API checks read the workflows through `--repo`: the upload environment's tag-only deployments and the tag rulesets that block update and deletion with no bypass and let only a team create the tags (H-RL-08), and the environment's reviewers with prevent self-review plus the job's check of the run's approvals (H-RL-11).
  Every check writes one record per measure in the shared result shape (schema 1, `source` `files` or `api`).
- **Changes.**
  `repo-hardening-apply` writes local commits until the maintainer confirms push and PR.
  Its file recipes edit a file whose lines all end in CRLF as they edit an LF one and write the CRLF back;
  a file with mixed endings keeps them as they are (#3212).
  Under `self-admin`, `repo-hardening-apply-settings plan` turns each GAP routed through the API into a numbered step (#2943, #2946).
  A step holds the exact `vetted-op` write, limited to the `repo-hardening-apply` grant, the `vetted-op-read --save` reads before and after it, and the values the read-back must show.
  Rulesets are written active with no bypass actor.
  The skill shows the whole plan and asks once, then runs each step as its own command line, so the permission prompt confirms each write.
  `verify --before-write` refuses a ruleset document changed since the plan (SHA-256), and `verify` compares the read-back with the expected values.
  The run stops at the first declined or failed write, failed read-back or differing value, and never retries on its own.
  Save names carry the plan's random id, and a save older than the plan counts as missing.
  The module starts no process and makes no network call.
  Measures the grant cannot change are listed to change by hand.
  Under `asf` it drafts INFRA tickets; under `delegated` it drafts a request on the channel the maintainer names:
  one ticket per measure group, and one request per recipient and measure group, with no ASF wording.
  Cloud changes are drafted as infrastructure code and never applied.
- **Opt-outs.**
  Per measure or per category, with a required reason and an optional `until` date, in the committed project configuration; personal-layer opt-outs are marked as personal.
  Opted-out measures stay in the summary; an expired `until` turns them back into GAPs.
  Opt-outs of measures mapped to zizmor audits are mirrored into the zizmor configuration of `workflow-security-audit`.
  `repo-hardening-report` applies the opt-outs, marks selected measures no check covered as UNKNOWN, and gives each measure a priority level from 1 (`critical`) to 5 (`exemplary`) (the catalogue's `priority`; under `asf`, the measure's `asf_priority`, and with `review_policy: ctr` its `ctr_priority`; above all of them, `priority_overrides`), orders by level then catalogue order,
  and settles the target level from `target_level`, the recorded `project_type`, or the type `repo-hardening-project-type` infers from the workflows and the git history.
  Open measures beyond the target are listed apart and left out of requests.
  It prints counts per category, the GAP and UNKNOWN rows with evidence, the opted-out measures, and the requests grouped by recipient (#2935).
- **Owners' confirmations.**
  The catalogue marks `confirmable = true` the measures an owner may confirm because the audit cannot read them: H-CL-13 to H-CL-15 for logging run outside the project, H-MN-06 and H-MN-07.
  The committed `confirm` map of `repo_health.hardening`, keyed by measure ID with `by` (a role or handle), `date` and an optional `until` (one year after `date` by default), turns only an UNKNOWN row into PASS, marked confirmed; a check's PASS or GAP is kept, with a warning, and an opt-out wins.
  A confirmation from the personal layer, past its `until`, naming no one in `by`, or of a measure that is not confirmable is listed under "Confirmations not applied", and the row keeps its status.
  `github_enterprise: false` or `owner_type: user` in the committed configuration makes H-MN-06 and H-MN-07 PASS with evidence starting `nothing to check: `.
  `repo-health-config hardening` validates the keys; the audit shows confirmed rows, unapplied confirmations and owner-run UNKNOWN rows, and offers the `confirm` lines for the maintainer to land, never writing the configuration itself.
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
- **Optional CI.**
  `plugins/magpie-setup/templates/workflows/repo-hardening.yml` runs the pinned `tools/repo-hardening/action.yml` weekly with `contents: read`.
  The action runs the file checks and offline zizmor on the checkout.
  The job has a 15-minute timeout.
  After project opt-outs, the step summary shows the number of file gaps and active zizmor findings.
  Either count above zero fails the check with exit code 1.
  An error running the checks fails the step with exit code 2.
  File checks marked UNKNOWN show what to confirm without blocking the run.
  It opens nothing and keeps audit state off the checkout.
- **Cloud providers.**
  The provider-neutral contract for identity discovery, trust, static credentials, permissions, session limit, storage protection and last use, and its shared conformance suite, have shipped, and so have the AWS, Google Cloud and Azure adapters, each passing the shared scenarios with recorded fixtures.
  Adapters take an injected runner that calls only the provider's reads in the closed `vetted-op-cloud` catalogue under the maintainer's read-only login, and report UNKNOWN for anything they could not read.
  A refused, denied or unparsable read, or a `vetted-op-cloud` launcher that cannot start, is a field-specific UNKNOWN, never a crash or an empty pass (#3013).
  Facts the catalogue has no read for stay UNKNOWN: for AWS, IAM user policies, and a response marked truncated; for Azure, deny assignments, token lifetime policies, last use and storage lifecycle or immutability rules.
  The contract evaluates H-CL-01 through H-CL-08 from normalized records; H-CL-09 through H-CL-12 are checked from the infrastructure code by `repo-hardening-check-files`, H-CL-11 finding a GAP for a root module with no remote state backend and leaving the backend's locking, versioning, encryption and identity access to confirm (#3036).
  It also evaluates the audit-logging measures H-CL-13 to H-CL-15 from an audit-logging record each adapter builds from the trail, sink, diagnostic-setting and log-storage reads (CloudTrail on AWS, log sinks, buckets, exclusions and the inherited audit configuration on Google Cloud, diagnostic settings and storage immutability on Azure).
  H-CL-01 to H-CL-08 and H-CL-15 never PASS when discovery finds no CI identity, or leaves out one that `cloud.<p>.identities` or `iam_users` names, an identity of an account or project the configuration does not list included;
  H-CL-15 also counts what CI can take by acting as another identity or by changing its own policies, and is UNKNOWN where that depends on what the audit does not read; H-CL-15 is also UNKNOWN when a CI identity holds a role the adapter does not know or signs in with an IAM user's access key.
  Logging run from another account, project or subscription is UNKNOWN naming that owner, confirmable; a permission of an in-scope CI identity that can disable, narrow or redirect the logging is still a GAP; each log class needs one intact, locked copy.
  The audit reads only the log storage the vetted-ops policy lists (`[cloud.aws] buckets`, `[cloud.azure] storage_accounts`); Azure Key Vaults come from `cloud.azure.key_vaults` in the project configuration (full resource IDs, also listed in the policy's `[cloud.azure] key_vaults`).
  The Google Cloud adapter reads the organization and folder IAM policies, each storage target's bucket IAM and the credential-lifetime list constraint itself when they are not passed; an unexpected ancestor type, an unrecognised constraint shape and a failed read are UNKNOWN, and a failed bucket read leaves UNKNOWN only the checks that use that bucket.
  The Azure adapter reads app registrations and managed identities named in `cloud.azure.identities` (a client ID string, `{client_id, kind: app}` or `{name, kind: managed-identity, resource_group}`) and each storage account's resource group itself; a non-blob storage endpoint is UNKNOWN.
  When normalized records cannot establish a gap, a measure is UNKNOWN with the fact to confirm; a definite gap in readable data takes precedence over that uncertainty.
  H-CL-02 resolves and compares expected numeric IDs only for subjects carrying those claims; a numeric-only customized subject without an expected repository ID is UNKNOWN, while absent, unreadable or invalid expected IDs do not affect default `repo:` subjects.
  H-CL-03 and H-CL-04 compare normalized action text case-insensitively.
  H-CL-03 makes only bare, service-wide and provider-wide role wildcards definite write gaps; other `*` and `?` patterns are UNKNOWN unless the adapter establishes `wildcard_write`.
  For H-CL-04, a no-deny provider considers only Allow grants and tests whether the unneeded action and grant patterns can match a common action; a provider with deny support receives coverage only from a matching unscoped Deny, normalized as an empty resource list or an exact `*` resource.
  H-CL-05 requires per-identity evidence that the cloud change was applied before the relying workflow: false is a GAP, while missing, unreadable or invalid evidence is UNKNOWN; definite duration gaps still win.
  A maximum passes only when `longest_job_seconds <= max_seconds <= max(longest_job_seconds, provider floor)`; AWS defaults to a 3600-second floor, and a maximum above the longest job is UNKNOWN when the provider has no configured floor, pending confirmation that the provider permits a lower lifetime.
  H-CL-06's lifecycle owner hint names the one configuration place for that storage target, not a global owner shared by all targets.
  Its retention is how long an earlier version stays recoverable: with versioning on, the age at which noncurrent versions are deleted, or `UNBOUNDED` when no rule expires them, which passes; with versioning off, the soft-delete period; a locked retention policy is a floor in both cases, a lifecycle rule on the current object's age does not shorten it, and `None` (not recorded by the provider) is UNKNOWN (#3018).
  H-CL-07 compares cloud identities with the identities current workflows log in as: false workflow-reference evidence is a GAP, true passes the identity check, and missing or unreadable evidence is UNKNOWN with a request to confirm that a workflow still logs in as the identity; identity last use remains supporting evidence only.
  Static credentials retain the time rule: last use before the cutoff is a GAP, while explicit `NeverUsed` is a GAP when created before the cutoff and passes when created on or after it; `NeverUsed` with missing, unreadable or invalid creation and `last_used=None` are UNKNOWN.
  H-CL-08 validates every actual and expected subject as a wildcard-free default or customized repository/environment subject before set equality can PASS; equal empty, malformed, wildcarded or wrong-repository sets are GAPs.
  Cloud checks are opt-in per provider; without a configured provider the cloud measures are asked as questions and the answers are kept with their date.
- **Cloud audit step.**
  The audit asks whether CI uses a cloud when the configuration is silent, and records the answer: `cloud: none` with `cloud_answered`, or the providers; a `none` that a workflow's cloud login contradicts makes the cloud rows UNKNOWN, and an unanswered question runs no cloud check.
  For a named provider the guided setup drafts the `cloud.<p>` block and the vetted-ops `[cloud.<p>]` table with its grants; it never writes the vetted-ops policy, runs `vetted-op-approve` or logs in, and hands the operator those as numbered steps in one message.
  Its only configuration write is the `cloud` and `cloud_answered` keys of `repo-health-config.md`, after confirmation, never committed.
  `repo-hardening-cloud plan` lists the reads an AWS account, Google Cloud project or Azure subscription still needs from the saved ones (exit 0 complete, 10 reads needed, 11 not converged) and counts them per operation, the maintainer confirms one `vetted-op-cloud batch` call per round, and `evaluate` writes the rows (exit 12 while the question is unanswered); anything not established is UNKNOWN, and a read still missing when the loop stopped reads `not read: the read plan did not converge`.
  With `--vetted-ops-policy`, `plan` and `evaluate` plan no read the vetted-ops policy would refuse (an ungranted operation, an unlisted scope, storage target or Key Vault) and report it UNKNOWN naming the policy line, and warn about each catalogue read the audit's caller is not granted; with `--not-before`, the audit run's start, they ignore rounds saved before it.
  The skill passes both, and a batch refused for the same reason twice in one run ends that scope's loop, so `evaluate` reports its reads UNKNOWN.
  A batch whose reads failed because the session expired prints the login command.
  `repo-health-config hardening` warns when a configured provider differs from the vetted-ops policy; storage targets and Key Vaults are a subset check, warning only about one the configuration lists and the policy lacks.
  The AWS adapter reads the policy of the trail's log bucket for H-CL-14 and H-CL-15: a statement that lets a CI identity delete objects, change the bucket policy or change the lifecycle rules is a GAP, no policy adds no grant, an unreadable one is UNKNOWN; `iam_users` comes from the configuration.
- **Cloud CLI access.**
  `aws`, `gcloud` and `az` run only through the `vetted-op-cloud` dispatcher: a closed catalogue of read operations, excluded from the sandbox, behind an `ask` rule, with a hook that refuses direct calls.
  Credentials live in dedicated folders under `~/.config/apache-magpie/cloud/` that the agent cannot read, and come from single sign-on (IAM Identity Center, `gcloud auth login` with service-account impersonation, `az login` through Entra ID) that the maintainer runs in their own terminal; key-based profiles are refused.
  Before each operation `vetted-op-cloud` checks that the provider's session comes from single sign-on (an IAM Identity Center role, a non-service gcloud account with no credential-file or token-file override, an Azure `user` account with no service principal), and otherwise refuses with the login command (#2928).
- **Cloud configuration as code.**
  Cloud changes are drafted as Terraform or OpenTofu (`cloud.iac.tool`), split into an access layer (federation, plan and apply identities, state backend) applied by an administrator through single sign-on, and a workload layer applied by CI.
  The workflow template plans in an environment with a required reviewer and applies the saved plan from the default branch through a second environment with required reviewers, passing the plan between the jobs only encrypted to a key that the apply environment alone holds; plan and apply use separate identities, each trusting one environment through GitHub OIDC, pinned by subject and numeric repository and owner IDs where the provider allows.
  The templates' layer directories (`cloud/access`, `cloud/workload`) and environments (`cloud-plan`, `cloud-apply`) are defaults, changed only in the copied workflow's `paths:` filters, `ACCESS_DIR`, `WORKLOAD_DIR` and `environment:` lines and in the access layer's `github_repository`, `plan_environment` and `apply_environment` inputs; no workflow step names a directory (#3079).
  `repo-hardening-apply-cloud plan` drafts the provider's recipes for every H-CL GAP measure of a summary into a drafts directory, each marked as an access or workload layer target with an apply order; every access layer draft precedes the workload layer drafts, and H-CL-06 and H-CL-09 carry drafts for both layers.
  Magpie never runs `plan` or `apply`.
- **Trusted publishing drafts.**
  `repo-hardening-apply-publish plan` drafts, for the H-RL-08 to H-RL-13 GAP measures, a start workflow on the default branch that checks a release tag's name, signature against KEYS and ancestry before starting the upload on the tag, and an upload workflow that checks its starter, builds without a registry identity, compares a final release with the voted files, attests provenance and an SBOM, and uploads from the one job with `id-token: write` in an environment whose approval by the starter it refuses; release candidates are uploaded under their candidate version, and `dry_run` is on by default.
  The templates' `@@…@@` placeholder values are quoted, so every template parses as YAML before it is filled in: the skill symlinks expose the templates under `.github/skills/`, where the ASF allowlist check parses every `.yml` as it is (#3189).
  Every value put into a workflow is validated first; the reviewers are two to six release-manager logins the user gives (`repo_health.hardening.publish`), with past release managers from the mail archive offered as candidates for an ASF project.
  Under `asf` the environment and the no-bypass tag-update ruleset go into `.asf.yaml` and the release-managers team and the tag-creation ruleset into an INFRA ticket draft, as `.asf.yaml` names no team (H-ASF-01); under `self-admin` the no-bypass ruleset is H-RL-08's `repo-hardening-apply-settings` recipe (shared with H-BR-07) and the rest is by hand; under `delegated` it is one admin request draft.
  For every profile it drafts the package owners' steps: the publisher to register per package, the registration script under `hardening-apply/scripts/` that fills in PyPI's form in the owner's own browser session (skipping projects that have it, stopping at PyPI's daily limit with a resume argument), and the retirement of the stored token after the first trusted upload, as an INFRA ticket draft (`asf`), an admin request draft (`delegated`) or by-hand steps (`self-admin`).
  That script keeps the owner's login in a private temporary browser profile and removes it when the run ends, also after an error or an interrupt; only `--profile-dir` keeps one (#3385).
  Magpie registers no trusted publisher, never runs the registration script, creates no environment, and files or sends nothing.
- **Guided session.**
  `hardening-guide` asks for a learning depth (`full`, `targeted` with the terms the user knows, or `brief`), infers the project type and target level for the user to confirm, runs the audit, and plans the GAP and UNKNOWN measures within the target by priority level, then category, then ID.
  It walks the plan one measure at a time; *do it now* runs `hardening-apply` with all of apply's confirmations, and the guide changes no file, setting or configuration itself and never writes `repo-health-config.md`.
  Every question offers *Pause here*; ASF wording is shown only under the `asf` profile.
  A measure is `verified` only when a later audit reads it as PASS, and a resumed session is reconciled with a fresh audit before any measure is walked.
- **Guide state and command.**
  The `hardening_guide` block holds `status` (`active`, `paused`, `finished`), the learning choice, the `pointer` answer, profile, project type, target level, the plan with per-item status, `later`, `deferred` and the paused `step`; it holds no secret, token or setting value.
  `repo-hardening-guide` changes it only through `start` (without a summary it saves the learning choice with an empty plan; `--replace` keeps the pointer answer), `mark`, `pause [--step N]`, `resume` (clears `step`), `reconcile`, `defer`, `pull` (the item is `pinned` and stays in the plan whatever the target), `set-learning`, `set-pointer`, `finish` and `discard` (removes only the guide block), and saves only a block that validates.
  The opt-in memory pointer is written only to a store that follows the user across machines and carries no measure, result or plan.
- **"Why it matters" sections.**
  A measure page may carry a `## Why it matters` section with four paragraphs, in this order, each opening with its bold label and a whole sentence on the same line: **What it is.**, **What it protects.**, **If you skip it.**, **Before you turn it on.**
  The catalogue validator (`--pages-dir`) checks the format of every section that is present; a page without one falls back to its title and the category page, and the guide says the detailed explanation is not written yet.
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
10. `hardening-guide` validates under `skill-and-tool-validate` and ships an eval suite; a paused session survives the end of the agent session and a resume re-reads the audit before continuing.
11. The catalogue validator refuses a `## Why it matters` section whose four labelled parts are missing, out of order, or do not open with a whole sentence.
12. A committed confirmation of a confirmable UNKNOWN measure shows as PASS (confirmed); a personal, expired, unattributed or unconfirmable one is listed under "Confirmations not applied" and the row keeps its status.
13. Cloud audit logging run outside the selected account, project or subscription is UNKNOWN with the owner named, unless an in-scope CI permission can disable or redirect it, which is a GAP.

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

The `cloud-templates` workflow runs `init -backend=false` and `validate` on every cloud template layer with Terraform and with OpenTofu, at each tool's minimum version; locally:

```bash
MAGPIE_CLOUD_TEMPLATES_VALIDATE=1 uv run --directory tools/repo-hardening --project . python -m pytest tests/test_cloud_templates.py -k test_templates_validate
```

## Known gaps

- **Limits of the cloud audit-logging reads.**
  An AWS trail that delivers to a bucket in another account is UNKNOWN with no owner named.
  On AWS only the trail's log bucket policy is read, not the policies of the buckets a project publishes to.
  <!-- gap-closes-when: none (narrative) -->
- **No pilot has run.**
  The catalogue, configuration block, state file, audit, apply skill's file, settings and cloud draft steps (#3068), the cloud templates, the adopt flow, the documentation (#3069) and both eval suites have shipped; the pilots on an ASF, a `self-admin` and a `delegated` repository are tracked in [apache/magpie#2914](https://github.com/apache/magpie/issues/2914), and the status stays `proposed` until they run ([apache/magpie#2885](https://github.com/apache/magpie/issues/2885)).
  <!-- gap-closes-when: none (narrative) -->
- **The guide's teaching text is partial.**
  `## Why it matters` is written for the critical and essential measures only; the standard, advanced and exemplary measures fall back to the category page, and the work continues a category at a time.
  <!-- gap-closes-when: none (narrative) -->
- **No pre-flight hint for a paused guide.**
  The shared pre-flight suggests a fresh audit rather than saying a paused hardening guide is waiting.
  <!-- gap-closes-when: none (narrative) -->
- **Open design questions.**
  One audit skill or one per category; whether a fingerprint change alone triggers a suggestion; the `share_state` default; batching of INFRA requests; whether the CI template ships first.
  <!-- gap-closes-when: none (narrative) -->
