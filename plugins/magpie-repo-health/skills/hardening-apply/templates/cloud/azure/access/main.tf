# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

# Access layer: the plan and apply user-assigned managed identities, their
# federated credentials for GitHub Actions, and their role assignments.
# Managed identities hold no secret or certificate, so no static credential
# can exist for them. An administrator applies this layer through single
# sign-on; CI never does, so the apply identity cannot widen its own trust or
# permissions.
#
# A federated credential matches the subject exactly. To pin the numeric
# repository and owner IDs as well, customise the repository's OIDC subject
# template to repository_owner_id, repository_id and environment, and set
# subject_format to "ids" (see the README).

provider "azurerm" {
  features {}
  subscription_id     = var.azure_subscription_id
  storage_use_azuread = true
}

resource "azurerm_resource_group" "ci" {
  name     = var.resource_group_name
  location = var.azure_location
}

resource "azurerm_user_assigned_identity" "ci" {
  for_each            = local.github_environments
  name                = "${var.name_prefix}-${each.key}"
  resource_group_name = azurerm_resource_group.ci.name
  location            = azurerm_resource_group.ci.location
}

locals {
  # One federated credential per (purpose, exact subject).
  federated_credentials = merge([
    for purpose, subjects in local.github_subjects : {
      for index, subject in subjects : "${purpose}-${index}" => { purpose = purpose, subject = subject }
    }
  ]...)

  role_assignments = merge(
    { for index, assignment in var.plan_role_assignments : "plan-${index}" => merge(assignment, { purpose = "plan" }) },
    { for index, assignment in var.apply_role_assignments : "apply-${index}" => merge(assignment, { purpose = "apply" }) },
  )
}

resource "azurerm_federated_identity_credential" "github" {
  for_each            = local.federated_credentials
  name                = "github-${each.key}"
  resource_group_name = azurerm_resource_group.ci.name
  parent_id           = azurerm_user_assigned_identity.ci[each.value.purpose].id
  issuer              = local.github_issuer
  audience            = ["api://AzureADTokenExchange"]
  subject             = each.value.subject
}

resource "azurerm_role_assignment" "workload" {
  for_each             = local.role_assignments
  scope                = each.value.scope
  role_definition_name = each.value.role
  principal_id         = azurerm_user_assigned_identity.ci[each.value.purpose].principal_id
  principal_type       = "ServicePrincipal"
}
