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
