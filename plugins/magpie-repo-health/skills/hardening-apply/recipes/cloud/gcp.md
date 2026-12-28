<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Google Cloud cloud draft recipes

Each section is one draft recipe for an H-CL gap. The draft tool extracts the
fenced code block into the target file, marks its layer, and orders access
layer drafts before workload layer drafts. Magpie never runs `terraform` or
`tofu plan` or `apply`; an administrator applies the access layer through
single sign-on, and the reviewed workflow applies the workload layer.

## H-CL-01: Remove static CI credentials

Layer: access
Target: cloud/access/h-cl-01-federation.tf
Format: hcl

Use Workload Identity Federation and service accounts instead of a service
account key. Retire existing user-managed keys with the administrator after the
workload has authenticated through federation.

```hcl
resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github-actions"
  display_name              = "GitHub Actions"
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-actions"
  display_name                       = "GitHub Actions OIDC"
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
  attribute_mapping = {
    "google.subject"                = "assertion.sub"
    "attribute.repository"          = "assertion.repository"
    "attribute.repository_id"       = "assertion.repository_id"
    "attribute.repository_owner_id" = "assertion.repository_owner_id"
  }
}

resource "google_service_account" "apply" {
  account_id   = "${var.name_prefix}-apply"
  display_name = "Cloud apply identity for ${var.github_repository}"
}
```

## H-CL-02: Bind trust to one repository and environment

Layer: access
Target: cloud/access/h-cl-02-trust-pins.tf
Format: hcl

Pin the provider condition to the repository and owner IDs and bind each
service account to one exact principal subject instead of a pool-wide
`principalSet`.

```hcl
resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-actions"
  attribute_mapping = {
    "google.subject"                = "assertion.sub"
    "attribute.repository_id"       = "assertion.repository_id"
    "attribute.repository_owner_id" = "assertion.repository_owner_id"
  }
  attribute_condition = "assertion.repository == '${var.github_repository}' && assertion.repository_id == '${var.github_repository_id}' && assertion.repository_owner_id == '${var.github_owner_id}'"
}

resource "google_service_account_iam_member" "apply" {
  service_account_id = google_service_account.apply.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://iam.googleapis.com/projects/${var.gcp_project_number}/locations/global/workloadIdentityPools/github-actions/subject/repository_id:${var.github_repository_id}:repository_owner_id:${var.github_owner_id}:environment:${var.apply_environment}"
}
```

## H-CL-03: Separate identities by purpose

Layer: access
Target: cloud/access/h-cl-03-purpose-roles.tf
Format: hcl

Give each CI purpose its own service account and explicit roles at the narrowest
resource scope. Do not reuse one project-wide admin binding for several jobs.

```hcl
resource "google_service_account" "publish" {
  account_id   = "${var.name_prefix}-publish"
  display_name = "Release publisher for ${var.github_repository}"
}

resource "google_storage_bucket_iam_member" "publish" {
  bucket = var.workload_bucket
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.publish.email}"
}
```

## H-CL-04: Exclude unused services

Layer: access
Target: cloud/access/h-cl-04-denies.tf
Format: hcl

Add a deny policy for services the workload does not use and remove unintended
project or inherited bindings at their source. A deny policy needs the
Google Cloud IAM deny policy support in the provider.

```hcl
resource "google_iam_deny_policy" "ci_guard" {
  parent       = urlencode("cloudresourcemanager.googleapis.com/projects/${var.gcp_project_id}")
  name         = "ci-exclude-unused-services"
  display_name = "Exclude unused services from CI identities"
  rules {
    description = "Deny unused services for the CI service accounts"
    deny_rule {
      denied_principals  = ["principal://iam.googleapis.com/projects/${var.gcp_project_number}/locations/global/workloadIdentityPools/github-actions/subject/*"]
      denied_permissions = var.unneeded_permissions
    }
  }
}
```

## H-CL-05: Match session length to job duration

Layer: access
Target: cloud/access/h-cl-05-session-limit.tf
Format: hcl

Keep the service account token lifetime at the one-hour default unless a long
job needs the organisation policy extension, and make the longest job fit the
chosen lifetime before relying on it.

```hcl
resource "google_org_policy_policy" "service_account_lifetime" {
  parent = "projects/${var.gcp_project_id}"
  name   = "projects/${var.gcp_project_id}/policies/iam.allowServiceAccountCredentialLifetimeExtension"
  spec {
    rules {
      enforce = var.extend_service_account_lifetime
    }
  }
}
```

## H-CL-06: Remove storage protection changes from CI grants

Layer: access
Target: cloud/access/h-cl-06-ci-grants.tf
Format: hcl

Remove storage delete and bucket-update roles from the CI service accounts and
add a deny guardrail so CI cannot shorten retention or delete versions. The
workload layer recipe declares bucket protection.

```hcl
resource "google_iam_deny_policy" "no_storage_protection_changes" {
  parent       = urlencode("cloudresourcemanager.googleapis.com/projects/${var.gcp_project_id}")
  name         = "ci-no-storage-protection-changes"
  display_name = "Deny CI changes to storage protection"
  rules {
    description = "CI may write objects but not change retention, versioning or delete versions"
    deny_rule {
      denied_principals = ["serviceAccount:${google_service_account.apply.email}"]
      denied_permissions = [
        "storage.objects.delete",
        "storage.objects.restore",
        "storage.buckets.update",
        "storage.buckets.delete",
      ]
    }
  }
}
```

## H-CL-06: Protect published storage in the workload layer

Layer: workload
Target: cloud/workload/h-cl-06-storage.tf
Format: hcl

Declare bucket versioning, soft delete, retention, public access prevention and
encryption in the workload layer. Apply this layer after the access layer
guardrail is in place.

```hcl
resource "google_storage_bucket" "workload" {
  name                        = var.workload_bucket
  location                    = var.gcp_region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }

  soft_delete_policy {
    retention_duration_seconds = var.retention_days * 86400
  }

  retention_policy {
    is_locked        = true
    retention_period = var.retention_days * 86400
  }

  encryption {
    default_kms_key_name = var.workload_kms_key_name
  }
}
```

## H-CL-07: Retire idle identities and credentials

Layer: access
Target: cloud/access/h-cl-07-retire-idle.tf
Format: hcl

Remove the idle service account and its bindings from configuration. Confirm
with the administrator that no workload still impersonates it, and retire its
user-managed keys before destroying the live account.

```hcl
removed {
  from = google_service_account.idle
  lifecycle {
    destroy = false
  }
}

# Ask the administrator to delete user-managed keys and stale IAM bindings of
# the retired service account.
```

## H-CL-08: Match the repository's OIDC subject

Layer: access
Target: cloud/access/h-cl-08-subject.tf
Format: hcl

Update the attribute condition and the exact principal subject to the format
GitHub emits for the repository's effective OIDC subject template. Keep the
numeric repository and owner IDs pinned in both places.

```hcl
locals {
  apply_subject = "repository_id:${var.github_repository_id}:repository_owner_id:${var.github_owner_id}:environment:${var.apply_environment}"
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-actions"
  attribute_mapping = {
    "google.subject"                = "assertion.sub"
    "attribute.repository_id"       = "assertion.repository_id"
    "attribute.repository_owner_id" = "assertion.repository_owner_id"
  }
  attribute_condition = "assertion.repository_id == '${var.github_repository_id}' && assertion.repository_owner_id == '${var.github_owner_id}'"
}

resource "google_service_account_iam_member" "apply" {
  service_account_id = google_service_account.apply.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://iam.googleapis.com/projects/${var.gcp_project_number}/locations/global/workloadIdentityPools/github-actions/subject/${local.apply_subject}"
}
```

## H-CL-09: Declare the access layer in code

Layer: access
Target: cloud/access/h-cl-09-scaffold.tf
Format: hcl

Pin the provider and declare the access layer from the access template. Commit
the lock file generated for the CI and maintainer platforms; the workload layer
recipe follows in the same change.

```hcl
terraform {
  required_version = ">= 1.9"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.gcp_project_id
  region  = var.gcp_region
}
```

## H-CL-09: Declare the workload layer in code

Layer: workload
Target: cloud/workload/h-cl-09-scaffold.tf
Format: hcl

Pin the same provider in the workload layer so its lock file covers the CI and
maintainer platforms. Keep publishing resources in this layer and the access
resources in the access layer.

```hcl
terraform {
  required_version = ">= 1.9"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.gcp_project_id
  region  = var.gcp_region
}
```

## H-CL-10: Separate plan and apply trust

Layer: access
Target: cloud/access/h-cl-10-plan-apply-trust.tf
Format: hcl

Create separate plan and apply service accounts and bind each to one exact
environment subject. The workflow template adds the `cloud-plan` and
`cloud-apply` review environments and keeps apply on the default branch.

```hcl
locals {
  ci_environments = {
    plan  = var.plan_environment
    apply = var.apply_environment
  }
  ci_subjects = {
    for purpose, environment in local.ci_environments :
    purpose => "repository_id:${var.github_repository_id}:repository_owner_id:${var.github_owner_id}:environment:${environment}"
  }
}

resource "google_service_account_iam_member" "ci" {
  for_each           = local.ci_environments
  service_account_id = google_service_account.ci[each.key].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://iam.googleapis.com/projects/${var.gcp_project_number}/locations/global/workloadIdentityPools/github-actions/subject/${local.ci_subjects[each.key]}"
}
```

## H-CL-11: Protect infrastructure state

Layer: access
Target: cloud/access/h-cl-11-state.tf
Format: hcl

Store state in a versioned Cloud Storage bucket with retention, public access
prevention and optional Cloud KMS encryption, then migrate to the remote
backend. The plan identity reads the state bucket; only apply writes it.

```hcl
resource "google_storage_bucket" "state" {
  name                        = var.state_bucket_name
  location                    = var.gcp_region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }

  soft_delete_policy {
    retention_duration_seconds = var.state_version_retention_days * 86400
  }

  encryption {
    default_kms_key_name = var.state_kms_key_name
  }
}

terraform {
  backend "gcs" {
    prefix = "workload"
  }
}
```

## H-CL-12: Detect drift on a schedule

Layer: workload
Target: .github/workflows/h-cl-12-drift.yml
Format: yaml

Schedule a read-only plan in the plan environment and fail visibly when the
exit code shows a difference. The scheduled job never logs in as the apply
identity and never reaches an apply step.

```yaml
name: cloud-drift

on:
  schedule:
    - cron: "17 6 * * 1"
  workflow_dispatch:

permissions: {}

jobs:
  drift:
    runs-on: ubuntu-latest
    environment: cloud-plan
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1
      - name: Plan for drift
        run: tofu -chdir=cloud/workload plan -lock=false -detailed-exitcode
```

## H-CL-13: Record administrative and identity operations in all regions

Layer: access
Target: cloud/access/h-cl-13-admin-logs.tf
Format: hcl

Google Cloud always writes the Admin Activity and System Event audit logs, and the `_Required` sink routes them to the `_Required` bucket, whose retention nobody can change; no resource is needed for them.
The audit reports a GAP only when the `_Required` sink is disabled or one of its exclusions names these logs.
Ask the project administrator to undo that change from their own session, and keep the CI service accounts off the roles the H-CL-15 recipe lists, which can change sinks and exclusions.
The draft holds only these notes for the reviewer.
Where the organization runs the logging centrally, for example through an aggregated sink at the folder or organization, confirm it with whoever runs it and record the confirmation in the `confirm` map of the `repo_health.hardening` block in the committed `repo-health-config.md`.

```hcl
# Nothing to declare: Google Cloud writes the Admin Activity and System Event
# audit logs for every project and routes them through the _Required sink to
# the _Required bucket, which keeps them for 400 days and cannot be changed.
#
# If the audit reports a GAP, the _Required sink was disabled or given an
# exclusion that names cloudaudit.googleapis.com/activity or
# cloudaudit.googleapis.com/system_event. Undo that from an administrator
# session; no CI service account should hold a role that can change sinks.
```

## H-CL-14: Record secret, key and publishing writes

Layer: access
Target: cloud/access/h-cl-14-data-access.tf
Format: hcl

Turn on the Data Access audit logs: `DATA_READ` and `DATA_WRITE` for Secret Manager and Cloud KMS, and `DATA_WRITE` for Cloud Storage.
Exempt no CI service account through `exempted_members`, or the audit reports a GAP.
Cloud Storage `DATA_WRITE` covers every bucket of the project, not only the publishing buckets; writes to publishing storage are usually rare, which keeps the volume low.
Data Access logs are billed as Cloud Logging ingestion beyond the free allotment, and are kept by the H-CL-15 recipe's locked bucket.
The `_Default` sink also keeps them for 30 days, so they are stored and paid for twice.
The check needs only the one locked copy: once the H-CL-15 sink routes them, a `google_logging_project_exclusion` with the filter `LOG_ID("cloudaudit.googleapis.com/data_access")`, which applies to the `_Default` sink only, avoids paying twice.
Never add that exclusion before the H-CL-15 sink is in place, or the logs reach no bucket at all.
Each `google_project_iam_audit_config` is authoritative for its service; never combine it with `google_project_iam_policy`, which would replace it.
An administrator applies this file through single sign-on.
An audit configuration set on the folder or organization (`google_folder_iam_audit_config`, `google_organization_iam_audit_config`) also counts; confirm it with its owner as the H-CL-13 recipe describes.

```hcl
locals {
  data_access_audit_logs = {
    "secretmanager.googleapis.com" = ["DATA_READ", "DATA_WRITE"]
    "cloudkms.googleapis.com"      = ["DATA_READ", "DATA_WRITE"]
    "storage.googleapis.com"       = ["DATA_WRITE"]
  }
}

resource "google_project_iam_audit_config" "data_access" {
  for_each = local.data_access_audit_logs
  project  = var.gcp_project_id
  service  = each.key

  dynamic "audit_log_config" {
    for_each = each.value
    content {
      log_type = audit_log_config.value
    }
  }
}
```

## H-CL-15: Keep audit logs where CI cannot change them

Layer: access
Target: cloud/access/h-cl-15-log-bucket.tf
Format: hcl

The Admin Activity and System Event logs already sit, locked, in the `_Required` bucket.
Route every Data Access log of the project to a log bucket with a locked retention, through a sink whose filter names this project's `data_access` log.
The lock is irreversible: a locked bucket's retention cannot be changed at all, and the bucket can be deleted only once it is empty.
A retention set too long cannot be undone, and one set too short cannot be extended either, only replaced by routing to a new locked bucket.
Apply the bucket first with `audit_log_bucket_locked = false`, check that the sink delivers and the retention is right, then set it to `true` in a second reviewed change; the audit passes only once it is locked.
Locking cannot be undone, and the retention can then never change.
The retention is the project's choice and has no default; keep the logs at least a year, because attacks are often found months after they began.
No CI service account may hold a role on the project that can change sinks, log buckets or exclusions, or the project's IAM policy, which can switch the Data Access logs off: `roles/owner`, `roles/editor`, `roles/logging.admin`, `roles/logging.configWriter`, `roles/resourcemanager.projectIamAdmin`, `roles/iam.securityAdmin` or `roles/resourcemanager.organizationAdmin`.
The access layer keeps them out of the CI service accounts' bindings, such as the apply service account's `apply_project_roles`, so the workload layer CI applies can never grant them back.
These measures stop CI identities, not an administrator session, which can still stop or redirect the logging; a separate log-archive project that the project's own administrators cannot change is the next step.
An administrator applies this file through single sign-on.
Where the logs are routed to another project, or by an aggregated sink of the folder or organization, confirm the locked copy with its owner and record the confirmation in the `confirm` map of the `repo_health.hardening` block in the committed `repo-health-config.md`.

```hcl
variable "audit_log_retention_days" {
  description = "Days the Data Access logs are kept; a locked bucket's retention cannot be changed."
  type        = number
  validation {
    condition     = var.audit_log_retention_days >= 1 && var.audit_log_retention_days <= 3650
    error_message = "Cloud Logging accepts 1 to 3650 days."
  }
}

variable "audit_log_bucket_locked" {
  description = "false for the first apply, true once checked; locking cannot be undone and fixes the retention for good."
  type        = bool
}

resource "google_logging_project_bucket_config" "audit_log" {
  project        = var.gcp_project_id
  location       = "global"
  bucket_id      = "audit-data-access"
  retention_days = var.audit_log_retention_days
  locked         = var.audit_log_bucket_locked
}

resource "google_logging_project_sink" "data_access" {
  name        = "audit-data-access"
  project     = var.gcp_project_id
  destination = "logging.googleapis.com/${google_logging_project_bucket_config.audit_log.id}"
  filter      = "logName = \"projects/${var.gcp_project_id}/logs/cloudaudit.googleapis.com%2Fdata_access\""
}

# Keep these roles out of every CI service account's project bindings:
# roles/owner, roles/editor, roles/logging.admin, roles/logging.configWriter,
# roles/resourcemanager.projectIamAdmin, roles/iam.securityAdmin and
# roles/resourcemanager.organizationAdmin.
```
