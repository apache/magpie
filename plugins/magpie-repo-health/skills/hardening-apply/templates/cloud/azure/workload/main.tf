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
# TEMPLATE: Azure workload layer, planned by CI with the plan identity
# and applied by CI after approval with the apply identity. Replace
# every <placeholder>. CI never applies the access layer.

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
    key                  = "cloud/workload.tfstate"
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
  apply_environment = "<apply-environment>"
}

resource "azurerm_resource_group" "workload" {
  name     = "<workload-resource-group>"
  location = "<azure-region>"
}

resource "azurerm_user_assigned_identity" "publish" {
  name                = "<publish-identity-name>"
  location            = azurerm_resource_group.workload.location
  resource_group_name = azurerm_resource_group.workload.name
}

resource "azurerm_federated_identity_credential" "publish" {
  name      = "github-publish"
  parent_id = azurerm_user_assigned_identity.publish.id
  issuer    = "https://token.actions.githubusercontent.com"
  audience  = ["api://AzureADTokenExchange"]
  subject   = "repo:${local.repository}:environment:${local.apply_environment}"
}

resource "azurerm_storage_account" "published" {
  name                            = "<published-storage-account>"
  resource_group_name             = azurerm_resource_group.workload.name
  location                        = azurerm_resource_group.workload.location
  account_tier                    = "Standard"
  account_replication_type        = "ZRS"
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

    restore_policy {
      days = 29
    }
  }
}

resource "azurerm_storage_container" "published" {
  name                  = "<published-container>"
  storage_account_id    = azurerm_storage_account.published.id
  container_access_type = "private"
}

resource "azurerm_storage_container_immutability_policy" "published" {
  storage_container_resource_manager_id = azurerm_storage_container.published.resource_manager_id
  immutability_period_since_creation_in_days = 30
  protected_append_writes_all_enabled   = true
}

resource "azurerm_role_assignment" "publish" {
  scope                = azurerm_storage_account.published.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.publish.principal_id
}

output "publish_client_id" {
  value = azurerm_user_assigned_identity.publish.client_id
}

output "published_storage_account" {
  value = azurerm_storage_account.published.name
}
