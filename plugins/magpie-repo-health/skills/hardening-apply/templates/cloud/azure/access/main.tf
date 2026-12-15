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
#
# TEMPLATE: Azure access layer, applied by a cloud administrator through
# single sign-on after review. Replace every <placeholder>. The state
# storage account is bootstrapped once by the administrator, imported
# into this layer, and then used by both layers through the azurerm
# backend with Entra ID authentication.

terraform {
  required_version = ">= 1.10"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }

  backend "azurerm" {
    resource_group_name  = "<state-resource-group>"
    storage_account_name = "<state-storage-account>"
    container_name       = "<state-container>"
    key                  = "cloud/access.tfstate"
    use_azuread_auth     = true
  }
}

provider "azurerm" {
  features {}

  subscription_id = "<subscription-id>"
  tenant_id       = "<tenant-id>"
}

locals {
  repository        = "<owner>/<repo>"
  plan_environment  = "<plan-environment>"
  apply_environment = "<apply-environment>"
}

resource "azurerm_resource_group" "state" {
  name     = "<state-resource-group>"
  location = "<azure-region>"
}

resource "azurerm_storage_account" "state" {
  name                            = "<state-storage-account>"
  resource_group_name             = azurerm_resource_group.state.name
  location                        = azurerm_resource_group.state.location
  account_tier                    = "Standard"
  account_replication_type        = "GRS"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  infrastructure_encryption_enabled = true

  blob_properties {
    versioning_enabled  = true
    change_feed_enabled = true

    delete_retention_policy {
      days = 30
    }

    container_delete_retention_policy {
      days = 30
    }
  }
}

resource "azurerm_storage_container" "state" {
  name                  = "<state-container>"
  storage_account_id    = azurerm_storage_account.state.id
  container_access_type = "private"
}

resource "azurerm_resource_group" "identities" {
  name     = "<identity-resource-group>"
  location = "<azure-region>"
}

resource "azurerm_user_assigned_identity" "plan" {
  name                = "<plan-identity-name>"
  location            = azurerm_resource_group.identities.location
  resource_group_name = azurerm_resource_group.identities.name
}

resource "azurerm_user_assigned_identity" "apply" {
  name                = "<apply-identity-name>"
  location            = azurerm_resource_group.identities.location
  resource_group_name = azurerm_resource_group.identities.name
}

# Azure matches the exact subject. Numeric repository and owner IDs are
# enforced only where the tenant supports claims-matching expressions.

resource "azurerm_federated_identity_credential" "plan" {
  name                = "github-plan"
  parent_id           = azurerm_user_assigned_identity.plan.id
  issuer              = "https://token.actions.githubusercontent.com"
  audience            = ["api://AzureADTokenExchange"]
  subject             = "repo:${local.repository}:environment:${local.plan_environment}"
}

resource "azurerm_federated_identity_credential" "apply" {
  name                = "github-apply"
  parent_id           = azurerm_user_assigned_identity.apply.id
  issuer              = "https://token.actions.githubusercontent.com"
  audience            = ["api://AzureADTokenExchange"]
  subject             = "repo:${local.repository}:environment:${local.apply_environment}"
}

resource "azurerm_role_assignment" "plan_reader" {
  scope                = "/subscriptions/<subscription-id>"
  role_definition_name = "Reader"
  principal_id         = azurerm_user_assigned_identity.plan.principal_id
}

resource "azurerm_role_assignment" "apply_workload" {
  scope                = "/subscriptions/<subscription-id>"
  role_definition_name = "Contributor"
  principal_id         = azurerm_user_assigned_identity.apply.principal_id
}

output "plan_client_id" {
  value = azurerm_user_assigned_identity.plan.client_id
}

output "apply_client_id" {
  value = azurerm_user_assigned_identity.apply.client_id
}
