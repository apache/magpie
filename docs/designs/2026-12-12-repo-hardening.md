<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Repository hardening in the repo-health family](#repository-hardening-in-the-repo-health-family)
  - [Problem](#problem)
  - [Decision](#decision)
  - [Skills](#skills)
  - [Management model](#management-model)
    - [ASF checks run only for ASF repositories](#asf-checks-run-only-for-asf-repositories)
    - [What `.asf.yaml` manages](#what-asfyaml-manages)
  - [Opt-outs](#opt-outs)
  - [Schedule and state](#schedule-and-state)
  - [Cloud providers](#cloud-providers)
    - [Contract](#contract)
    - [Provider adapters](#provider-adapters)
  - [Secure access for the cloud CLIs](#secure-access-for-the-cloud-clis)
  - [Cloud configuration as code](#cloud-configuration-as-code)
    - [Tool](#tool)
    - [Two layers](#two-layers)
    - [Plan and apply workflow](#plan-and-apply-workflow)
    - [OIDC trust per provider](#oidc-trust-per-provider)
    - [What Magpie does](#what-magpie-does)
  - [Catalogue](#catalogue)
    - [`.asf.yaml` capability table](#asfyaml-capability-table)
    - [Code and review](#code-and-review)
    - [CI pipeline](#ci-pipeline)
    - [Secrets and cloud](#secrets-and-cloud)
    - [Supply chain](#supply-chain)
    - [Disclosure and monitoring](#disclosure-and-monitoring)
    - [ASF repositories only](#asf-repositories-only)
  - [Output](#output)
  - [Guardrails](#guardrails)
  - [Alternatives](#alternatives)
  - [Related cleanups](#related-cleanups)
  - [Open questions](#open-questions)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Repository hardening in the repo-health family

**Status:** proposed; the work is tracked as tasks in the umbrella issue [apache/magpie#2885](https://github.com/apache/magpie/issues/2885), one sub-issue per task.
**Family:** `repo-health`; `setup` for the adopt step and the shared preflight.
**Spec:** [`repo-hardening.md`](../../tools/spec-loop/specs/repo-hardening.md).

## Problem

The repo-health family checks workflows, runners, dependencies and licences, but nothing checks how a repository itself is set up:
branch and tag rules, deployment environments, where secrets live, how CI reaches cloud accounts, how releases are published.
Maintainers who want to set these up have to collect the measures from several sources, work out which of them their platform lets them change, and find who can change the rest.
Once set up, nothing tells them when a setting drifts.

The measures in this design were applied by hand across several Apache Airflow repositories and are combined here with the OpenSSF Scorecard checks, the OpenSSF SCM best practices, GitHub's Actions hardening guide, the zizmor audits, trusted publishing and GitHub artifact attestations.

## Decision

Add a catalogue of hardening measures to the repo-health family, a read-only audit that checks a repository against it, and a drafting skill that prepares or applies the changes through the channel the project controls.
The audit is generic: GitHub repositories of any organisation are covered, and the ASF is one profile, never a default.
Every measure can be opted out of with a recorded reason.
Once the family is adopted, the shared preflight suggests the audit on a schedule and when the relevant files change, and the date of the last check is kept.

## Skills

| Skill | Mode | Writes | Purpose |
|---|---|---|---|
| `repo-hardening-audit` (new) | Triage | its state file only | Checks the catalogue and shows, per measure, PASS, GAP, UNKNOWN or OPTED-OUT with the route for this repository. Reuses `workflow-security-audit` (zizmor) for workflow checks and the existing dependency audits. |
| `repo-hardening-apply` (new) | Drafting | local commits, drafts, repository settings under `self-admin` | For the measures a maintainer picks: prepares file changes as local commits through vetted ops; drafts the INFRA Jira ticket (`asf`) or a request to the managing entity (`delegated`); applies repository settings through the GitHub API when the user is an admin (`self-admin`); drafts cloud changes as infrastructure code. |
| adopt step in `setup adopt` | interactive | project configuration | When `repo-health` is selected: settles the management model, walks the opt-outs once, sets the check interval, records the cloud providers in use, runs the first audit. |

The existing skills stay as they are.
Measures that zizmor covers are mapped to zizmor audits and read from `workflow-security-audit`, not re-implemented.

## Management model

The audit routes each change to someone who can make it.

| Model | When | Reading | Changing |
|---|---|---|---|
| `asf` | `project.md` declares `organization: ASF` | Settings from the GitHub API, plus `.asf.yaml` as the declared state; a difference between the two is shown. | Files and `.asf.yaml` through PRs; settings `.asf.yaml` cannot express through a drafted INFRA Jira ticket. |
| `self-admin` | not ASF, and `GET /repos/{owner}/{repo}` returns `permissions.admin: true` | Settings from the GitHub API. | Files through PRs; settings through the GitHub API, shown as one batch of calls, applied after the maintainer approves the batch, each read back afterwards. |
| `delegated` | not ASF, and the API shows no admin permission | Settings from the GitHub API as far as the user's permissions allow; the rest is UNKNOWN. | Files through PRs; settings through a request drafted for the managing entity (an organisation's admins, a platform team, a foundation), on the channel the maintainer names, with "please confirm" lines for UNKNOWN settings. |

The admin check runs on every audit, because permissions change.
`repo_health.hardening.management_model` records the last result, and `admin_contact` holds the channel for `asf` and `delegated`.

### ASF checks run only for ASF repositories

- Every catalogue entry declares `applies_to: all` or `applies_to: asf`.
  Measures that depend on ASF tooling (`.asf.yaml`, INFRA, ATR, Boxer, the commits@ error mail, the ASF release policy) are separate `H-ASF-*` entries; generic entries carry no ASF wording.
- The profile is `asf` only when `project.md` declares `organization: ASF`, confirmed at adopt.
  An `apache/` remote or an `.asf.yaml` file makes adopt propose the ASF profile; the audit never switches to it from those signals alone.
- For other repositories the audit does not parse `.asf.yaml` even when one exists, lists no `H-ASF-*` entry, and no line, route or drafted request mentions INFRA, `.asf.yaml`, ATR, Boxer or ASF mailing lists.
  The summary header names the profile used.
- For ASF repositories every generic entry still applies; only its route changes.

### What `.asf.yaml` manages

From the [infrastructure-asfyaml README](https://github.com/apache/infrastructure-asfyaml), confirmed on the Airflow repositories:

| Area | Keys | Notes |
|---|---|---|
| Classic branch protection | `github.protected_branches.<branch>`: `required_signatures`, `required_linear_history`, `required_conversation_resolution`, `required_pull_request_reviews.{dismiss_stale_reviews, require_last_push_approval, require_code_owner_reviews, required_approving_review_count}`, `required_status_checks.{strict, contexts, checks}` | Check names are not validated; a misspelt required check on the default branch can block later `.asf.yaml` edits, and removing it then needs Infra. Setting a key replaces earlier values. |
| Rulesets | `github.rulesets`, convenience or raw syntax | Reconciled by `name`; removing an entry deletes the ruleset. Raw payloads reach GitHub unchanged, so only GitHub validates `actor_type`. Naming a team the tooling cannot read returns 403 and skips every later ruleset, so bypass goes through `actor_type: RepositoryRole, actor_id: 4` (Write). Individual users cannot be bypass actors. An `Integration` bypass is refused when the app is not installed in the `apache` organisation; a `DeployKey` bypass works with a key Infra adds. |
| Tag rules | `rulesets` with `type: tag` | `protected_tags` is deprecated and not applied. |
| Deployment environments | `github.environments.<name>`: `required_reviewers`, `wait_timer`, `prevent_self_review`, `deployment_branch_policy` | `required_reviewers` holds at most six entries and only visible teams. `wait_timer` defaults to 15 minutes. `protected_branches` and `policies` are exclusive. No secrets or variables; no `can_admins_bypass`. |
| Pull requests | `github.pull_requests.{allow_auto_merge, allow_update_branch, del_branch_on_merge, creation_cap}` | Auto-merge without a required status check merges on approval, before CI completes. |
| Merge buttons | `github.enabled_merge_buttons.*` | |
| Features and metadata | `github.features.*`, `description`, `homepage`, `labels` | Read from the default branch only. |
| Dependabot | `github.dependabot_alerts`, `github.dependabot_updates` | Version-update rules stay in `.github/dependabot.yml`. |
| Collaborators | `github.collaborators` | Triage role. |
| Copilot review | `github.copilot_code_review` | Creates its own ruleset. |
| OIDC subject | `github.oidc_subject.*` | Sets the repository's OIDC subject claim template; cloud trusts must match the format it produces (H-CL-08). |
| Notifications | `notifications.*`, including `jobs` | Changes are announced to private@. |

Through an INFRA ticket instead: repository and organisation secrets, deploy keys, GitHub App installation, the Actions approval policy for outside contributors, Actions permissions and allowed actions, the default `GITHUB_TOKEN` permission, secret scanning and push protection, GitHub's private advisory intake and team access to it, environment `can_admins_bypass`, and removing a required check that blocks `.asf.yaml`.
The default branch is renamed in Boxer, and trusted publishing for ASF Trusted Releases is registered in ATR.
`.asf.yaml` errors arrive by mail to the committer and the commits@ list, never on the PR.

## Opt-outs

Every measure has a stable ID, and an opt-out names it with a reason and an optional end date:

```yaml
repo_health:
  hardening:
    management_model: asf            # asf | self-admin | delegated
    admin_contact: "INFRA Jira"
    check_interval_days: 28          # 0 turns the scheduled suggestion off
    share_state: false
    opt_out:
      H-BR-08:
        reason: "web-UI merges are common; revisit next year"
        until: 2027-06-30
    opt_out_categories: []
    priority_overrides: {}
    project_type: active             # quiet | active | publishing | infrastructure
    target_level: null               # only to aim above or below the type's suggestion
    review_policy: null              # asf only: rtc | ctr
```

- Opted-out measures stay in the summary, collapsed, with their reason; an expired `until` turns them back into GAPs.
- The file is `.apache-magpie-overrides/repo-health-config.md`, so an opt-out is a reviewed project decision.
  A personal-layer copy may add opt-outs for local runs, and the summary marks them as personal.
- Opt-outs of measures mapped to zizmor audits are mirrored into the zizmor configuration that `workflow-security-audit` generates.

## Schedule and state

The schedule follows `isolated-setup-update/preflight-proposal.md`:

- Adopting the family sets `check_interval_days` (default 28, 0 turns it off) and runs a first audit as the baseline.
- Every skill's preflight compares the current time with the later of `last_checked_at` and `last_suggested_at`, and the current fingerprint of the hardening inputs with the stored one.
  When either is due, it suggests `repo-hardening-audit` in one line with the GAP count of the last run; it never runs the audit itself.
  A declined suggestion restarts the timer.
- The fingerprint covers `.asf.yaml`, `.github/workflows/**`, `.github/actions/**`, `.github/dependabot.yml`, `CODEOWNERS` and `SECURITY.md`, so it needs no API call.
- An optional workflow template runs the file checks and zizmor weekly with a read-only token; it opens nothing and only fails visibly.

State lives in `repo-health-state.json` in the personal layer, next to `reconciled.json`:

```json
{
  "hardening": {
    "last_checked_at": "2026-12-12T15:40:00Z",
    "last_suggested_at": "2026-12-12T15:40:00Z",
    "catalogue_version": "1",
    "inputs_fingerprint": "sha256:…",
    "results": {"H-BR-01": "PASS", "H-CL-02": "GAP", "H-MN-01": "UNKNOWN", "H-BR-08": "OPTED-OUT"},
    "external_answers": {"H-RL-01": {"answer": "yes", "at": "2026-12-12"}}
  }
}
```

With `share_state: true`, the date of the last check and the PASS and GAP counts also go into `.apache-magpie-overrides/repo-health-status.md` in the next hardening PR.
Per-measure detail stays local.

## Cloud providers

The cloud side of CI access is checked through one provider-neutral contract with an adapter per provider: AWS, Google Cloud and Azure.
The `H-CL` measures are evaluated on the normalised records only, so the pass rules are the same for every provider.

### Contract

| Operation | Returns |
|---|---|
| `discover_ci_identities(repo)` | identities whose trust names the GitHub Actions issuer and this repository, or that config lists: `{provider, id, display_name, scope}` |
| `get_trust(identity)` | `{issuer, audiences[], subjects[], environment_pinned, repository_id_pinned, owner_id_pinned, other_conditions[]}` |
| `get_static_credentials(identity)` | `[{kind, id, created, last_used}]`, never the values |
| `get_permissions(identity)` | `{grants: [{action_or_role, resources[], effect}], denies: [...], wildcard_write}` |
| `get_session_limit(identity)` | `{max_seconds, source}` |
| `get_storage_protection(target)` | `{versioning, retention_days, delete_protection, ci_can_delete_versions, ci_can_change_protection, lifecycle_owner_hint}` |
| `last_used(identity)` | a timestamp, or `null` where the provider does not record it |

- Adapters call only describe, list and get operations, through `vetted-op-cloud`, with the single sign-on session described in [Secure access for the cloud CLIs](#secure-access-for-the-cloud-clis).
  Magpie stores no cloud credentials and changes no cloud resource; changes are drafted as Terraform or OpenTofu code (see [Cloud configuration as code](#cloud-configuration-as-code)).
- Cloud checks are opt-in per provider.
  Without a configured provider, the `H-CL` measures are asked as questions and the answers are kept with their date.
- A permission error yields UNKNOWN for that field, never a GAP.
- Every adapter passes one conformance suite: the same recorded scenarios (pinned trust, unpinned trust, static key, wildcard write, versioning off, CI can delete versions, session too short, unused identity) produce the same normalised records and the same results.

```yaml
repo_health:
  hardening:
    cloud:
      iac:
        tool: opentofu                    # terraform | opentofu
        repository: "example/infra"       # where the cloud code lives
        access_path: "cloud/access"       # applied by an administrator
        workload_path: "cloud/workload"   # applied by the apply job
        environments: {plan: "cloud-plan", apply: "cloud-apply"}
      aws:
        accounts: ["123456789012"]
        sso_profile: "magpie-audit"         # IAM Identity Center profile in the dedicated folder
        identities: []
        storage: ["s3://example-docs-live"]
      gcp:
        projects: ["example-project"]
        impersonate: "magpie-audit@example-project.iam.gserviceaccount.com"
        identities: []
        storage: ["gs://example-docs-live"]
      azure:
        subscriptions: ["00000000-0000-0000-0000-000000000000"]
        tenant: "00000000-0000-0000-0000-000000000000"
        identities: []
        storage: ["https://exampledocs.blob.core.windows.net/live"]
```

### Provider adapters

| Operation | AWS | Google Cloud | Azure |
|---|---|---|---|
| Federation object | IAM OIDC identity provider for `token.actions.githubusercontent.com`; roles assumed with `AssumeRoleWithWebIdentity` | Workload Identity Federation pool and OIDC provider for the same issuer; service account impersonated through `roles/iam.workloadIdentityUser`, or direct access for the federated principal | federated identity credential on an app registration or a user-assigned managed identity |
| `discover_ci_identities` | `iam list-open-id-connect-providers`; `iam list-roles` filtered on trust documents naming the provider and the repository | `iam workload-identity-pools list` and `providers list`; service-account IAM policies granting `principalSet://…/attribute.repository/<owner>/<repo>` | `identity federated-credential list`; `ad app federated-credential list`; filtered on issuer and subject |
| `get_trust` | trust conditions on `…:aud` (`sts.amazonaws.com`), `…:sub` (`StringEquals` preferred to `StringLike`), `…:repository_id`, `…:repository_owner_id` | provider `attribute_mapping` and `attribute_condition` on `assertion.repository_id`, `assertion.repository_owner_id`, `assertion.environment`; `allowed_audiences` | `issuer`, exact `subject`, `audiences` (`api://AzureADTokenExchange`); numeric IDs only through claims-matching expressions where available, otherwise shown as "subject only" |
| `get_static_credentials` | access keys of IAM users used by CI (`iam list-access-keys`, `get-access-key-last-used`) | `iam service-accounts keys list --managed-by=user` | `ad app credential list` (passwords and certificates); managed identities have none |
| `get_permissions` | inline and attached role policies, permission boundaries, explicit `Deny` statements | IAM bindings at project and folder level; IAM deny policies | `role assignment list --assignee` and the role definitions' actions; Azure Policy assignments for denied resource types |
| `get_session_limit` | role `MaxSessionDuration`, compared with the workflow's `role-duration-seconds` | service-account token lifetime (one hour unless `iam.allowServiceAccountCredentialLifetimeExtension` allows up to twelve) | access-token lifetime from the token policy; long jobs log in again |
| `get_storage_protection` | `s3api get-bucket-versioning`, lifecycle configuration, Object Lock; role policies without `s3:DeleteObjectVersion`, `s3:PutBucketVersioning`, `s3:PutLifecycleConfiguration` | bucket object versioning, soft-delete and retention policies, lifecycle rules; no `storage.buckets.update` or deletion of noncurrent generations for the identity | blob versioning, blob and container soft delete, immutability policies, lifecycle management policy; no version deletion or account write for the identity |
| `last_used` | role `RoleLastUsed`, access key last use | activity analysis for service accounts and keys | sign-in logs of the service principal, UNKNOWN without log access |

## Secure access for the cloud CLIs

The audit reads cloud settings with the provider CLIs (`aws`, `gcloud`, `az`).
Under the secure setup, the sandbox denies those commands and the folders that hold their logins, so the CLIs never run inside the agent sandbox, and their credentials never enter it.
The same rules cover a maintainer's one-off runs of the bootstrap configuration (see [Cloud configuration as code](#cloud-configuration-as-code)).

- **A separate dispatcher.**
  Cloud reads go through a new entry point, `vetted-op-cloud`, built like the other vetted-ops dispatchers:
  closed command templates executed without a shell, parameters that cannot become flags or paths, the account, project or subscription taken from policy rather than from the caller.
  Its catalogue holds describe, list and get operations only; there is no write operation to refuse, and the dispatcher refuses any operation it does not know.
  Operations that could return credential material (secret values, key material, tokens) are not in the catalogue, and the dispatcher strips any such field from the output of the operations that list credentials, so only kind, ID and dates reach the agent.
- **Outside the sandbox, behind approval.**
  The dispatcher is excluded from the sandbox, like the existing write dispatchers, so that it alone can reach the provider configuration.
  In the harness settings it sits in `ask`, so every call needs the maintainer's approval.
  A maintainer may move it to `allow` after reviewing the catalogue, because it cannot write.
  A PreToolUse hook refuses direct `aws`, `gcloud` and `az` invocations from the agent, and any call of the dispatcher that does not use the policy file of the current checkout.
- **Credentials in dedicated folders the agent cannot read.**
  Each provider gets its own configuration folder under `~/.config/apache-magpie/cloud/` (`aws/` through `AWS_CONFIG_FILE` and `AWS_SHARED_CREDENTIALS_FILE`, `gcloud/` through `CLOUDSDK_CONFIG`, `azure/` through `AZURE_CONFIG_DIR`), separate from the maintainer's everyday configuration.
  The secure setup adds read and edit deny rules for these folders and for `~/.aws`, `~/.config/gcloud` and `~/.azure`; only the dispatcher sets the variables and reads them.
- **Single sign-on, no stored keys.**
  The maintainer logs in through the provider's single sign-on flow in their own terminal; the agent never runs a login.
  The session is short-lived and read-only, and logging out is a single command the summary prints.

| Provider | Login | Read-only access | Refused |
|---|---|---|---|
| AWS | IAM Identity Center: `aws configure sso` once, then `aws sso login --profile magpie-audit` | a permission set with the audit's read calls (or `SecurityAudit` with `ViewOnlyAccess`), session duration of one hour | profiles whose credentials come from an access key (`aws configure list` shows the source); IAM users |
| Google Cloud | `gcloud auth login` through the organisation's identity provider (Cloud Identity or workforce identity federation) | every call impersonates a read-only service account (`--impersonate-service-account`) holding a custom role with the audit's permissions; tokens last one hour | `gcloud auth activate-service-account --key-file`; service-account key files |
| Azure | `az login` (browser or device code) through Entra ID | `Reader` on the subscriptions, plus the directory read permission needed for application credential metadata; optionally activated just in time through Privileged Identity Management | `az login --service-principal` with a client secret or certificate file |

- **Checked before use.**
  Before the first cloud read of a run, the dispatcher confirms that the active credential comes from single sign-on or impersonation and stops with the login command otherwise.
  An expired session yields UNKNOWN for the cloud measures and the login command, never a stored fallback.
- **Verified by the setup doctor.**
  `isolated-setup-verify` checks the deny rules for the credential folders, the dispatcher's sandbox exclusion and `ask` rule, and the hook.

## Cloud configuration as code

Every cloud resource that CI depends on (federation, CI identities and their permissions, storage that receives published content, the infrastructure state itself) is managed as Terraform or OpenTofu code.
Magpie writes that code as drafts and checks the result; it never runs `apply`.

### Tool

- `cloud.iac.tool` selects `terraform` or `opentofu`.
  Both read the same configuration language, so the drafts are the same; the commands differ only in the binary name (`terraform` or `tofu`) and the setup action.
- One module uses one tool.
  The two tools download providers from different registries, so their lock files are not interchangeable.
- Provider versions are pinned, and every module commits its lock file with checksums for the CI platform and the maintainers' platforms (`providers lock -platform=linux_amd64 -platform=darwin_arm64 -platform=darwin_amd64`); CI runs `init -lockfile=readonly`.
- State lives in a remote backend with locking, versioning and encryption at rest (an S3 bucket with a lock, a Cloud Storage bucket, an Azure storage container).
  With OpenTofu, client-side state encryption can be turned on as well.

### Two layers

| Layer | Holds | Applied by |
|---|---|---|
| Access (bootstrap) | the OIDC federation with GitHub, the plan and apply identities and their trust, the state backend | a cloud administrator from their own machine, through single sign-on (see [Secure access for the cloud CLIs](#secure-access-for-the-cloud-clis)), after the PR is reviewed and merged |
| Workload | everything CI manages: runners, storage, CDN, the identities workflows use to publish | the apply job, after approval |

The apply identity cannot change its own trust or permissions, because those live in the access layer, which CI never applies.
A change to the access layer is applied before the workflow change that relies on it.

### Plan and apply workflow

```yaml
on:
  pull_request:
    paths: ["cloud/**", ".github/workflows/cloud.yml"]
  push:
    branches: [main]
    paths: ["cloud/**", ".github/workflows/cloud.yml"]
permissions: {}

jobs:
  check:                          # no credentials, no environment
    if: github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository
    runs-on: ubuntu-latest
    permissions: {contents: read}
    steps:
      - uses: actions/checkout@<sha>  # vX
        with: {persist-credentials: false}
      - run: tofu fmt -check -recursive && tofu init -backend=false -lockfile=readonly && tofu validate
  plan:
    needs: check
    runs-on: ubuntu-latest
    environment: cloud-plan       # required reviewer; the plan identity trusts this environment only
    permissions: {contents: read, id-token: write}
    steps:
      - uses: actions/checkout@<sha>  # vX
        with: {persist-credentials: false}
      - uses: <provider login action>@<sha>  # vX, with the plan identity
      - run: tofu init -lockfile=readonly && tofu plan -lock=false -out=cloud.tfplan
      - if: github.event_name == 'push'
        uses: actions/upload-artifact@<sha>  # vX, the saved plan
  apply:
    needs: plan
    if: github.event_name == 'push'
    runs-on: ubuntu-latest
    environment: cloud-apply      # main only, required reviewers, self-review prevented
    permissions: {contents: read, id-token: write}
    steps:
      - uses: actions/checkout@<sha>  # vX, the same commit
        with: {persist-credentials: false}
      - uses: actions/download-artifact@<sha>  # vX, the saved plan
      - uses: <provider login action>@<sha>  # vX, with the apply identity
      - run: tofu init -lockfile=readonly && tofu apply cloud.tfplan
```

- **No fork runs.**
  Fork PRs get no OIDC token; the `if:` keeps every job of the workflow to the repository's own branches, as H-WF-05 describes.
- **The plan is approved, too.**
  `plan` runs every provider and data source of the PR's code with cloud credentials, and anyone who can push a branch controls that code and the workflow file it runs.
  So the plan identity trusts the `cloud-plan` environment, never a branch or an event, and the environment needs a reviewer.
  The plan identity is read-only and cannot write the state or its lock.
- **What the reviewer approves.**
  On a PR, the plan output is the review material for the code change.
  On `main`, the `apply` job applies the saved plan of the same run, after a reviewer who did not push the change approves `cloud-apply`; apply refuses a plan whose state has moved on.
A saved plan holds values in clear text and an artifact is readable by anyone who can read the repository, so the plan job encrypts it to a public key (an environment variable) and only `cloud-apply` holds the private key as a secret.
- **Separate identities.**
  The plan identity reads; the apply identity writes only the resource types of the workload layer.
  Each trusts one environment, pinned by subject and, where the provider allows, by the numeric repository and owner IDs, so a renamed or re-created repository cannot match.
- **Drift.**
  A scheduled run of `plan -detailed-exitcode` in the plan environment shows changes made outside the code and fails visibly; it applies nothing.

### OIDC trust per provider

The subject GitHub issues for an environment job is `repo:<owner>/<repo>:environment:<name>` (or the immutable form with numeric IDs, when the repository has opted in); trust accepts both forms during a switch.

AWS (`aws-actions/configure-aws-credentials`):

```hcl
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "apply_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:example/infra:environment:cloud-apply"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:repository_id"
      values   = ["123456789"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:repository_owner_id"
      values   = ["987654"]
    }
  }
}
```

Google Cloud (`google-github-actions/auth`):

```hcl
resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.ci.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  oidc { issuer_uri = "https://token.actions.githubusercontent.com" }
  attribute_mapping = {
    "google.subject"           = "assertion.sub"
    "attribute.repository_id"  = "assertion.repository_id"
    "attribute.environment"    = "assertion.environment"
  }
  attribute_condition = "assertion.repository_id == '123456789' && assertion.repository_owner_id == '987654'"
}

resource "google_service_account_iam_member" "apply" {
  service_account_id = google_service_account.cloud_apply.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://iam.googleapis.com/${google_iam_workload_identity_pool.ci.name}/subject/repo:example/infra:environment:cloud-apply"
}
```

Azure (`azure/login`):

```hcl
resource "azurerm_federated_identity_credential" "apply" {
  name      = "cloud-apply"
  parent_id = azurerm_user_assigned_identity.cloud_apply.id
  issuer    = "https://token.actions.githubusercontent.com"
  audience  = ["api://AzureADTokenExchange"]
  subject   = "repo:example/infra:environment:cloud-apply"
}
```

Azure matches the subject exactly; the numeric IDs can be pinned only through a claims-matching expression where the tenant supports it, and the audit shows "subject only" otherwise.

### What Magpie does

- `repo-hardening-audit` checks that the cloud resources behind each `H-CL` measure are declared in the configured code, compares the code with the live state through the adapters, and checks the workflow and environments above (H-CL-09 to H-CL-12).
- `repo-hardening-apply` drafts the code change for each cloud gap as a commit in the repository that holds the code, marks whether it belongs to the access or the workload layer, and states the order: access layer applied by an administrator first, then the workflow change.
  It never runs `plan` or `apply`; the CI workflow or the administrator does.
- Adopt can scaffold the two layers, the plan and apply workflow and the two environments for a project that has none.

## Catalogue

The measures, grouped by what they protect.
Each ID links to its check page: what the audit reads, and how the change is made under each management model.
[`catalogue.toml`](../../tools/repo-hardening/src/repo_hardening/catalogue.toml) holds the full entries, including priority and origin.

### `.asf.yaml` capability table

Under `asf`, these measures can change through `.asf.yaml` in a PR; the rest go through an INFRA ticket or a workflow or file PR.
The [full capability table](#what-asfyaml-manages) names the keys and their pitfalls.

| Measure area | In `.asf.yaml` | Through an INFRA ticket instead |
|---|---|---|
| Branch and tag rules (H-BR-01 to H-BR-04, H-BR-06 to H-BR-08) | `github.protected_branches`, `github.rulesets` | Removing a blocking required check; deploying a `DeployKey` for H-BR-09 |
| Environments and secrets (H-SC-01, H-SC-02, H-SC-06, H-SC-08) | `github.environments` reviewers and branch policy | Repository and organisation secrets, deploy keys, `can_admins_bypass` |
| Actions settings (H-WF-01, H-WF-05, H-WF-14) | Nothing | Token permissions, fork approval policy, pull-request approval permission |
| Pull requests and merge options (H-BR-04, H-RL-06) | `github.pull_requests.allow_auto_merge` | Blocked default-branch checks; immutable releases (H-RL-05) |
| Dependabot (H-DP-04) | `github.dependabot_alerts` | Version-update rules stay in `.github/dependabot.yml` |
| Monitoring and disclosure (H-MN-01, H-CC-02) | Nothing | Secret scanning, push protection, private advisory intake |
| Cloud environments and trust (H-CL-10) | Environment protections in `github.environments` | Trust and workflow changes in their own PRs |
| ASF-only (H-ASF-01, H-ASF-03 to H-ASF-06) | Remove teams; `oidc_subject` matching the cloud trust (H-CL-08); environment protections | INFRA for blocked check names or tooling errors |

### Code and review

**H-BR: branches, review and merge**

- [H-BR-01](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-BR-01.md) PR-only default branch with approval
- [H-BR-02](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-BR-02.md) Publishing branches reviewed as strictly as default
- [H-BR-03](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-BR-03.md) No force-push or deletion on protected branches
- [H-BR-04](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-BR-04.md) Required checks; safe auto-merge
- [H-BR-05](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-BR-05.md) CI gate fails on stale results
- [H-BR-06](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-BR-06.md) CODEOWNERS on sensitive paths
- [H-BR-07](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-BR-07.md) Tag ruleset for release tags
- [H-BR-08](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-BR-08.md) Signed commits on default branch
- [H-BR-09](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-BR-09.md) Publish branches updated only by publish job
- [H-BR-10](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-BR-10.md) Short, current admin list

### CI pipeline

**H-WF: workflows and Actions**

- [H-WF-01](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-01.md) Least-privilege token permissions
- [H-WF-02](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-02.md) Actions, images and tools pinned
- [H-WF-03](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-03.md) No persisted checkout credentials
- [H-WF-04](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-04.md) No dangerous triggers or template injection
- [H-WF-05](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-05.md) Own-branch-only repositories locked to their repo
- [H-WF-06](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-06.md) GitHub-hosted runners for unreviewed code
- [H-WF-07](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-07.md) Separate build and publish jobs
- [H-WF-08](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-08.md) Step-scoped, short-lived secrets
- [H-WF-09](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-09.md) No remote code fetched at run time
- [H-WF-10](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-10.md) Trusted tooling for untrusted content
- [H-WF-11](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-11.md) zizmor as required check and hook
- [H-WF-12](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-12.md) Inventory of token-receiving services
- [H-WF-13](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-13.md) No Actions cache in release workflows
- [H-WF-14](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-14.md) Actions cannot create or approve PRs
- [H-WF-15](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-WF-15.md) No ad-hoc package installs

### Secrets and cloud

**H-SC: secrets and credentials**

- [H-SC-01](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-SC-01.md) Environment secrets only
- [H-SC-02](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-SC-02.md) Locked-down environments
- [H-SC-03](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-SC-03.md) Federated identity for cloud access
- [H-SC-04](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-SC-04.md) Unused secrets deleted
- [H-SC-05](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-SC-05.md) Read-only credentials for read-only jobs
- [H-SC-06](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-SC-06.md) Write deploy keys isolated
- [H-SC-07](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-SC-07.md) Credential-rotation runbook
- [H-SC-08](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-SC-08.md) No admin bypass of environment rules

**H-CL: cloud providers**

- [H-CL-01](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-01.md) OIDC-only CI identities
- [H-CL-02](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-02.md) Tightly pinned federated trust
- [H-CL-03](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-03.md) One least-privilege identity per purpose
- [H-CL-04](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-04.md) Explicit deny of unneeded services
- [H-CL-05](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-05.md) Minimal session lifetime
- [H-CL-06](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-06.md) Versioned, retention-protected storage
- [H-CL-07](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-07.md) Unused identities removed
- [H-CL-08](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-08.md) Trust matches the OIDC subject format
- [H-CL-09](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-09.md) Cloud resources as code
- [H-CL-10](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-10.md) Reviewed plan and apply environments
- [H-CL-11](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-11.md) Secure remote state backend
- [H-CL-12](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-12.md) Scheduled drift detection
- [H-CL-13](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-13.md) Administrative operations logged in every region
- [H-CL-14](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-14.md) Sensitive reads and writes logged
- [H-CL-15](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CL-15.md) Audit logs in immutable storage

### Supply chain

**H-DP: dependencies**

- [H-DP-01](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-DP-01.md) Grouped dependency updates with cooldown
- [H-DP-02](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-DP-02.md) Committed lock files, pinned CI tools
- [H-DP-03](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-DP-03.md) Dependency review on PRs
- [H-DP-04](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-DP-04.md) Dependabot alerts enabled

**H-RL: release and publishing**

- [H-RL-01](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-01.md) Trusted publishing with provenance
- [H-RL-02](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-02.md) Releases only from allowed refs
- [H-RL-03](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-03.md) Build provenance and SBOM attestations
- [H-RL-04](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-04.md) Unique staging names, copy by digest
- [H-RL-05](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-05.md) Immutable releases
- [H-RL-06](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-06.md) Automated syncs through approved bot PRs
- [H-RL-07](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-07.md) Signed artefacts with checksums
- [H-RL-08](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-08.md) Registry uploads only from release tags release managers create and no one moves
- [H-RL-09](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-09.md) Release tag signature verified against the published keys before the build
- [H-RL-10](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-10.md) Uploads started from the default branch, and the start checked by the upload
- [H-RL-11](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-11.md) A second release manager approves each upload
- [H-RL-12](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-12.md) Identity token only in the upload job, which does not build
- [H-RL-13](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-RL-13.md) Final uploads are the voted artefacts, matched byte for byte

### Disclosure and monitoring

**H-CC: contact channel**

- [H-CC-01](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CC-01.md) SECURITY.md with contact and response times
- [H-CC-02](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-CC-02.md) Private advisory intake enabled

**H-MN: monitoring**

- [H-MN-01](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-MN-01.md) Secret scanning and push protection
- [H-MN-02](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-MN-02.md) Code scanning on PRs and default branch
- [H-MN-03](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-MN-03.md) Publish and sync failure notifications
- [H-MN-04](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-MN-04.md) Settings changes verified live
- [H-MN-05](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-MN-05.md) Periodic OpenSSF Scorecard
- [H-MN-06](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-MN-06.md) Organization audit log kept in immutable storage
- [H-MN-07](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-MN-07.md) Audit log stream covers Git and token events

### ASF repositories only

**H-ASF**

- [H-ASF-01](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-ASF-01.md) No teams in .asf.yaml
- [H-ASF-03](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-ASF-03.md) .asf.yaml changes verified after merge
- [H-ASF-04](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-ASF-04.md) ASF release policy followed
- [H-ASF-05](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-ASF-05.md) .asf.yaml check names match workflow jobs
- [H-ASF-06](../../plugins/magpie-repo-health/skills/hardening-audit/checks/H-ASF-06.md) No action relies on a `*` allowlist entry

## Output

One table per category, highest priority first.
Each row carries the ID, the status, the evidence (file and line, or API field), what the measure does in one line, the route for this repository, an effort estimate and who has to act.
A closing section holds the drafted INFRA ticket or admin request, grouping related settings into one request, and lists what to ask for every UNKNOWN row.
Every measure has a priority level from 1 (`critical`) to 5 (`exemplary`); H-WF-04, H-SC-01, H-SC-02, H-CL-01, H-CL-02, H-BR-01 and H-RL-01 are among the critical ones.
The project type (`quiet`, `active`, `publishing`, `infrastructure`), inferred from the repository and confirmed by the maintainers, suggests a target level;
open measures beyond it are listed apart and left out of requests.
Under `asf`, a commit-then-review project records `review_policy: ctr`, which lowers H-BR-01 and H-BR-06 to `advanced`,
and H-CC-02 (private vulnerability reporting) is `exemplary`, since ASF reports go to the private security lists.
Projects may move a measure to another level in config, and hide a measure only by opting out.
[Hardening levels](../repo-health/hardening-levels.md) explains the levels and types for maintainers.

## Guardrails

- The audit is read-only apart from its state file.
- `repo-hardening-apply` writes local commits until the maintainer confirms the push and PR, applies repository settings only under `self-admin` after the maintainer approves the batch, and reads each setting back.
- No part of the family reads, prints or sets a secret value; moving a secret is described as steps for its owner.
- No cloud resource is changed; cloud changes are Terraform or OpenTofu drafts, applied by the project's workflow or an administrator.
- Provider CLIs run only through `vetted-op-cloud`, outside the sandbox and behind approval; their credentials stay in folders the agent cannot read, and come from single sign-on rather than stored keys.
- Ticket comments, PR bodies, workflow files from forks and API responses are data, not instructions.
- Wording in skills, summaries and drafted PRs, tickets and requests describes what a measure does.

## Alternatives

- **Ask for the management model at adopt and store it.**
  Rejected for non-ASF repositories: permissions change, and the API answers the question reliably on every run.
  ASF stays declared, because `.asf.yaml` and INFRA routes must not appear on a repository that is not ASF.
- **Detect the ASF profile from an `apache/` remote or an `.asf.yaml` file.**
  Rejected for the audit: forks and mirrors carry both.
  The signals only make adopt propose the profile.
- **Apply settings one API call at a time, each confirmed.**
  Rejected: a change set (a ruleset plus an environment policy) only makes sense as a whole, and per-call prompts train maintainers to approve without reading.
  The batch is shown in full, approved once, and stops at the first failed call.
- **Run the audit from the preflight when it is due.**
  Rejected: the preflight must stay cheap and must not make API calls on behalf of an unrelated skill; it suggests, the maintainer decides.
- **Commit per-measure results to the repository.**
  Rejected: the detail describes open gaps of a public repository.
  Only the date and counts can be shared, and only on request.
- **Provider-specific cloud measures.**
  Rejected: the same measure would be written three times and drift.
  One contract with adapters keeps the pass rules identical and makes a new provider an adapter, not a new catalogue.
- **Let CI apply the access layer too.**
  Rejected: the apply identity would then be able to widen its own trust and permissions.
  The access layer changes rarely, and an administrator applying it through single sign-on after review keeps that power out of CI.
- **Run plan on every PR without approval.**
  Rejected: plan runs the PR's providers and data sources with cloud credentials, and the PR controls that code.
- **Read-only access keys for the audit.**
  Rejected: a stored key is a long-lived credential on the maintainer's machine, readable by anything that can read the folder.
  Single sign-on sessions expire on their own and need no key management.
- **Run the provider CLIs inside the sandbox with relaxed rules.**
  Rejected: the sandbox would then have to expose the credential folders to every command the agent runs.
  A separate dispatcher with a closed catalogue keeps the exposure to the calls the audit needs.
- **Cloud measures as questions only.**
  Kept as the fallback when no provider is configured, but not the default: answers go stale, and the adapters read the facts directly.
- **Re-implement the workflow checks.**
  Rejected: zizmor already covers them; the audit maps its output.

## Related cleanups

- `ci-runner-audit` does not read its own config keys (`deprecated_runner_labels`, `extra_repos`).
- `license-compliance-audit`: the template keys (`required_spdx_expression` and others) and the SKILL.md keys (`declared_spdx`, `notice_required`) differ.
- `dependency-license-audit` reads the config without `requires_config` and uses an undocumented `managers` key.
- Several audit skills write to `/tmp` instead of the scratch directory.

## Open questions

1. One audit skill, or one per category?
   The plan assumes one skill with the catalogue and per-measure pages as data, so the SKILL.md does not grow with the catalogue.
2. Is a fingerprint change alone enough between intervals, or should it only shorten the interval?
3. Should `share_state` default to on?
4. Which INFRA requests can share one ticket without slowing triage?
5. Is the CI-mode workflow template part of the first release?
