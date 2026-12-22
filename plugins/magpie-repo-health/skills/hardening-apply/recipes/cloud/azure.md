<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Azure cloud draft recipes

Each section is one draft recipe for an H-CL gap. The draft tool extracts the
fenced code block into the target file, marks its layer, and orders access
layer drafts before workload layer drafts. Magpie never runs `terraform` or
`tofu plan` or `apply`; an administrator applies the access layer through
single sign-on, and the reviewed workflow applies the workload layer.

## H-CL-01: Remove static CI credentials

Layer: access
Target: cloud/access/h-cl-01-federation.tf
Format: hcl

Replace app registration secrets and certificates with a user-assigned managed
identity and a federated identity credential for GitHub OIDC. Retire the old
application credentials with the administrator after the workload uses the
federated identity.

```hcl
resource "azurerm_user_assigned_identity" "apply" {
  name                = "${var.name_prefix}-apply"
  location            = var.azure_location
  resource_group_name = azurerm_resource_group.ci.name
}

resource "azurerm_federated_identity_credential" "apply" {
  name                = "github-${var.apply_environment}"
  resource_group_name = azurerm_resource_group.ci.name
  parent_id           = azurerm_user_assigned_identity.apply.id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = "https://token.actions.githubusercontent.com"
  subject             = "repo:${var.github_repository}:environment:${var.apply_environment}"
}
```

## H-CL-02: Bind trust to one repository and environment

Layer: access
Target: cloud/access/h-cl-02-trust-pins.tf
Format: hcl

Use one federated identity credential per environment with an exact subject.
Pin the numeric repository and owner IDs through the repository's customised
OIDC subject template where the tenant supports it; otherwise record the
subject-only limit and keep the credential to one environment.

```hcl
resource "azurerm_federated_identity_credential" "apply" {
  name                = "github-apply"
  resource_group_name = azurerm_resource_group.ci.name
  parent_id           = azurerm_user_assigned_identity.apply.id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = "https://token.actions.githubusercontent.com"
  subject             = "repository_id:${var.github_repository_id}:repository_owner_id:${var.github_owner_id}:environment:${var.apply_environment}"
}
```

## H-CL-03: Separate identities by purpose

Layer: access
Target: cloud/access/h-cl-03-purpose-roles.tf
Format: hcl

Create one managed identity per purpose and assign a narrow custom role at the
resource or resource-group scope the job writes. Do not assign Owner,
Contributor or an access-administration role.

```hcl
resource "azurerm_user_assigned_identity" "publish" {
  name                = "${var.name_prefix}-publish"
  location            = var.azure_location
  resource_group_name = azurerm_resource_group.ci.name
}

resource "azurerm_role_assignment" "publish" {
  scope                = var.workload_scope
  role_definition_name = azurerm_role_definition.publish.name
  principal_id         = azurerm_user_assigned_identity.publish.principal_id
}

resource "azurerm_role_definition" "publish" {
  name  = "${var.name_prefix}-publish"
  scope = var.workload_scope
  permissions {
    actions     = ["Microsoft.Storage/storageAccounts/blobServices/containers/blobs/write"]
    not_actions = []
  }
  assignable_scopes = [var.workload_scope]
}
```

## H-CL-04: Exclude unused services

Layer: access
Target: cloud/access/h-cl-04-denies.tf
Format: hcl

Azure role assignments do not have an explicit deny effect. Grant only the
actions the workload uses in a custom role and list the provider operations to
exclude in `not_actions`; audit parent-scope and group assignments for anything
broader.

```hcl
resource "azurerm_role_definition" "ci_guard" {
  name  = "${var.name_prefix}-ci-guard"
  scope = var.workload_scope
  permissions {
    actions = ["Microsoft.Storage/storageAccounts/blobServices/containers/blobs/*"]
    not_actions = [
      "Microsoft.Storage/storageAccounts/blobServices/containers/delete",
      "Microsoft.Storage/storageAccounts/blobServices/containers/write",
      "Microsoft.Storage/storageAccounts/delete",
      "Microsoft.Authorization/roleAssignments/write",
    ]
  }
  assignable_scopes = [var.workload_scope]
}
```

## H-CL-05: Match session length to job duration

Layer: access
Target: cloud/access/h-cl-05-session-limit.tf
Format: hcl

Entra ID fixes the federated token lifetime for managed identities. Confirm the
tenant's session lifetime and keep the longest job within it, or split the job;
record the confirmed limit in the access layer inputs.

```hcl
variable "workload_identity_token_lifetime_seconds" {
  description = "Confirmed Entra ID federated token lifetime for the workload identity, in seconds."
  type        = number
  default     = 3600

  validation {
    condition     = var.workload_identity_token_lifetime_seconds >= 300 && var.workload_identity_token_lifetime_seconds <= 3600
    error_message = "Record the confirmed Entra ID token lifetime and size the longest job to fit within it."
  }
}
```

## H-CL-06: Remove storage protection changes from CI grants

Layer: access
Target: cloud/access/h-cl-06-ci-grants.tf
Format: hcl

Use a custom role without storage delete, container write or account write
actions, and give the apply identity only blob writes on the workload scope.
The workload layer recipe declares versioning, soft delete and the delete lock.

```hcl
resource "azurerm_role_definition" "apply" {
  name  = "${var.name_prefix}-apply"
  scope = var.workload_scope
  permissions {
    actions = [
      "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read",
      "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/write",
    ]
    not_actions = [
      "Microsoft.Storage/storageAccounts/blobServices/containers/delete",
      "Microsoft.Storage/storageAccounts/delete",
      "Microsoft.Storage/storageAccounts/write",
    ]
  }
  assignable_scopes = [var.workload_scope]
}
```

## H-CL-06: Protect published storage in the workload layer

Layer: workload
Target: cloud/workload/h-cl-06-storage.tf
Format: hcl

Declare blob versioning, soft delete, point-in-time restore, infrastructure
encryption and no account keys in the workload layer. Apply this layer after
the access layer guardrail is in place.

```hcl
resource "azurerm_storage_account" "workload" {
  name                            = var.workload_storage_account_name
  resource_group_name             = var.workload_resource_group_name
  location                        = var.azure_location
  account_tier                    = "Standard"
  account_replication_type        = "GRS"
  min_tls_version                 = "TLS1_2"
  infrastructure_encryption_enabled = true
  shared_access_key_enabled       = false

  blob_properties {
    versioning_enabled            = true
    change_feed_enabled           = true
    delete_retention_policy {
      days = var.retention_days
    }
    container_delete_retention_policy {
      days = var.retention_days
    }
    restore_policy {
      days = var.retention_days - 1
    }
  }
}

resource "azurerm_management_lock" "workload_storage" {
  name       = "protect-workload-storage"
  scope      = azurerm_storage_account.workload.id
  lock_level = "CanNotDelete"
}
```

## H-CL-07: Retire idle identities and credentials

Layer: access
Target: cloud/access/h-cl-07-retire-idle.tf
Format: hcl

Remove the idle managed identity and its role assignments from configuration.
Confirm with the administrator that no workflow still signs in as it and remove
any old app credentials before destroying the live identity.

```hcl
removed {
  from = azurerm_user_assigned_identity.idle
  lifecycle {
    destroy = false
  }
}

# Ask the administrator to remove stale app credentials and role assignments of
# the retired identity.
```

## H-CL-08: Match the repository's OIDC subject

Layer: access
Target: cloud/access/h-cl-08-subject.tf
Format: hcl

Match the federated identity credential's subject to the effective GitHub OIDC
subject template. When the repository's custom template is active, use the
customised claim order; otherwise keep the default repository and environment
subject.

```hcl
resource "azurerm_federated_identity_credential" "apply" {
  name                = "github-apply"
  resource_group_name = azurerm_resource_group.ci.name
  parent_id           = azurerm_user_assigned_identity.apply.id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = "https://token.actions.githubusercontent.com"
  subject             = "repo:${var.github_repository}:environment:${var.apply_environment}"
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
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

provider "azurerm" {
  features {}
  use_oidc            = true
  storage_use_azuread = true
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
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

provider "azurerm" {
  features {}
  use_oidc            = true
  storage_use_azuread = true
}
```

## H-CL-10: Separate plan and apply trust

Layer: access
Target: cloud/access/h-cl-10-plan-apply-trust.tf
Format: hcl

Give the plan and apply identities separate managed identities and one
federated credential each, tied to its own environment. The workflow template
adds the `cloud-plan` and `cloud-apply` review environments and keeps apply on
the default branch.

```hcl
locals {
  ci_environments = {
    plan  = var.plan_environment
    apply = var.apply_environment
  }
}

resource "azurerm_user_assigned_identity" "ci" {
  for_each            = local.ci_environments
  name                = "${var.name_prefix}-${each.key}"
  location            = var.azure_location
  resource_group_name = azurerm_resource_group.ci.name
}

resource "azurerm_federated_identity_credential" "ci" {
  for_each            = local.ci_environments
  name                = "github-${each.key}"
  resource_group_name = azurerm_resource_group.ci.name
  parent_id           = azurerm_user_assigned_identity.ci[each.key].id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = "https://token.actions.githubusercontent.com"
  subject             = "repo:${var.github_repository}:environment:${each.value}"
}
```

## H-CL-11: Protect infrastructure state

Layer: access
Target: cloud/access/h-cl-11-state.tf
Format: hcl

Store state in an Azure storage account with blob versioning, soft delete,
point-in-time restore, no account keys and a delete lock, with OIDC for the
backend. Migrate to this backend after the access layer is bootstrapped.

```hcl
resource "azurerm_storage_account" "state" {
  name                            = var.state_storage_account_name
  resource_group_name             = azurerm_resource_group.ci.name
  location                        = var.azure_location
  account_tier                    = "Standard"
  account_replication_type        = "GRS"
  min_tls_version                 = "TLS1_2"
  infrastructure_encryption_enabled = true
  shared_access_key_enabled       = false

  blob_properties {
    versioning_enabled  = true
    change_feed_enabled = true
    delete_retention_policy {
      days = var.state_version_retention_days
    }
    container_delete_retention_policy {
      days = var.state_version_retention_days
    }
    restore_policy {
      days = var.state_version_retention_days - 1
    }
  }
}

terraform {
  backend "azurerm" {
    use_oidc = true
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
        run: terraform -chdir=cloud/workload plan -lock=false -detailed-exitcode
```

## H-CL-13: Record administrative and identity operations in all regions

Layer: access
Target: cloud/access/h-cl-13-activity-log.tf
Format: hcl

Add a diagnostic setting on the subscription that sends every activity-log category to the log storage account of the H-CL-15 recipe.
Where that measure already passes, replace `azurerm_storage_account.audit_log.id` with the resource ID of the existing log storage account.
The activity log is global, so one setting covers every region.
The subscription needs its own setting for this measure, even when a management-group setting also exports its activity log.
An administrator applies this file through single sign-on; it belongs to the access layer, never to the workload layer that CI applies.
Where the organization keeps the activity log centrally, for example in another subscription's storage, confirm its protection with whoever runs it and record the confirmation in the `confirm` map of the `repo_health.hardening` block in the committed `repo-health-config.md`.

```hcl
data "azurerm_subscription" "current" {}

locals {
  activity_log_categories = [
    "Administrative",
    "Security",
    "ServiceHealth",
    "Alert",
    "Recommendation",
    "Policy",
    "Autoscale",
    "ResourceHealth",
  ]
}

resource "azurerm_monitor_diagnostic_setting" "activity_log" {
  name               = "audit-activity-log"
  target_resource_id = data.azurerm_subscription.current.id
  storage_account_id = azurerm_storage_account.audit_log.id

  dynamic "enabled_log" {
    for_each = local.activity_log_categories
    content {
      category = enabled_log.value
    }
  }
}
```

## H-CL-14: Record secret, key and publishing writes

Layer: access
Target: cloud/access/h-cl-14-resource-logs.tf
Format: hcl

Send each Key Vault's `AuditEvent` logs, which record secret and key reads and writes, and each publishing storage account's blob `StorageWrite` logs to the log storage account of the H-CL-15 recipe.
Where H-CL-15 already passes, replace `azurerm_storage_account.audit_log.id` with the resource ID of the existing log storage account.
The `audit` or `allLogs` category group counts too, but the single categories keep the volume, and the storage it is paid for in, low.
Azure sends a resource's logs only to a storage account in the resource's own region, so a vault or publishing account in another region needs a log storage account there, set up as the H-CL-15 recipe sets up this one.
An administrator applies this file through single sign-on.

```hcl
variable "key_vault_ids" {
  description = "Resource IDs of the Key Vaults that CI reads secrets or keys from."
  type        = list(string)
}

variable "publishing_storage_account_ids" {
  description = "Resource IDs of the storage accounts that receive published content."
  type        = list(string)
}

resource "azurerm_monitor_diagnostic_setting" "key_vault" {
  for_each           = toset(var.key_vault_ids)
  name               = "audit-key-vault"
  target_resource_id = each.value
  storage_account_id = azurerm_storage_account.audit_log.id

  enabled_log {
    category = "AuditEvent"
  }
}

resource "azurerm_monitor_diagnostic_setting" "publishing_writes" {
  for_each           = toset(var.publishing_storage_account_ids)
  name               = "audit-publishing-writes"
  target_resource_id = "${each.value}/blobServices/default"
  storage_account_id = azurerm_storage_account.audit_log.id

  enabled_log {
    category = "StorageWrite"
  }
}
```

## H-CL-15: Keep audit logs where CI cannot change them

Layer: access
Target: cloud/access/h-cl-15-log-storage.tf
Format: hcl

Declare the log storage account with blob versioning and version-level immutability under a default policy that allows protected append writes, since Azure Monitor writes its logs as append blobs.
Azure creates the policy unlocked, and the provider replaces the whole storage account when `immutability_policy` changes, so the lock is never set through Terraform.
Apply first with `audit_log_immutability_state = "Unlocked"` and check the period.
Then lock it outside Terraform from the maintainer's administrator session with `az storage account update --resource-group <resource-group> --name <account> --immutability-state Locked`, and set `audit_log_immutability_state = "Locked"` so the next plan shows no change; the audit passes only once it is locked.
Extend a locked period the same way, with `az storage account update` and the variable changed to match.
If a plan ever shows that the log storage account must be replaced, stop: do not apply it.
`prevent_destroy` makes such a plan fail instead.
The lock is irreversible: a locked policy cannot be unlocked, and nobody can change or delete a log blob before its period ends.
A retention set too long cannot be undone for anything already logged, and is paid for in storage; one set too short can be extended.
The retention is the project's choice and has no default; keep the logs at least a year, because attacks are often found months after they began.
No CI identity may change the diagnostic settings, the immutability policy, the storage account or role assignments: keep `Owner`, `Contributor`, `Storage Account Contributor`, `Monitoring Contributor`, `Log Analytics Contributor`, `User Access Administrator` and `Role Based Access Control Administrator` out of the CI identities' role assignments on the subscription, this account, the vaults and the publishing accounts.
The access layer holds those assignments, so the workload layer CI applies can never grant them back.
These measures stop CI identities, not an administrator session, which can still stop or redirect the logging; a separate log-archive subscription that the project's own administrators cannot change is the next step.
List the account under `storage_accounts` in the `[cloud.azure]` section of the vetted-ops cloud policy, or the audit cannot read its immutability and reports UNKNOWN.
An administrator applies this file through single sign-on, before the diagnostic settings that send to it.
Where the logs land in a storage account of another subscription, confirm its protection with that subscription's owner and record the confirmation in the `confirm` map of the `repo_health.hardening` block in the committed `repo-health-config.md`.

```hcl
variable "audit_log_storage_account_name" {
  description = "Name of the storage account that receives the audit logs."
  type        = string
}

variable "audit_log_resource_group_name" {
  description = "Resource group of the audit log storage account."
  type        = string
}

variable "audit_log_retention_days" {
  description = "Days each log blob stays immutable; once locked, extend it only with az storage account update."
  type        = number
  validation {
    condition     = var.audit_log_retention_days >= 1
    error_message = "The immutability period needs at least one day."
  }
}

variable "audit_log_immutability_state" {
  description = "Unlocked to create the account; Locked only after az storage account update has locked it, so the plan matches."
  type        = string
  validation {
    condition     = contains(["Unlocked", "Locked"], var.audit_log_immutability_state)
    error_message = "Use Unlocked to create the account, and Locked once the policy is locked with az storage account update."
  }
}

resource "azurerm_storage_account" "audit_log" {
  name                            = var.audit_log_storage_account_name
  resource_group_name             = var.audit_log_resource_group_name
  location                        = var.azure_location
  account_tier                    = "Standard"
  account_replication_type        = "GRS"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false

  blob_properties {
    versioning_enabled = true
  }

  immutability_policy {
    state                         = var.audit_log_immutability_state
    allow_protected_append_writes = true
    period_since_creation_in_days = var.audit_log_retention_days
  }

  # A change to immutability_policy replaces the account; never let a plan do that.
  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_management_lock" "audit_log" {
  name       = "protect-audit-log-storage"
  scope      = azurerm_storage_account.audit_log.id
  lock_level = "CanNotDelete"
}
```
