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

# State backend: one storage account with a container per layer. Blob
# versioning, blob and container soft delete, point-in-time restore,
# infrastructure encryption,
# Entra ID authentication only (no account keys), TLS 1.2, a delete lock.
# Blob leases lock the state. The CI identities reach only the workload
# container: plan reads it, apply writes it.

resource "azurerm_storage_account" "state" {
  name                              = var.state_storage_account_name
  resource_group_name               = azurerm_resource_group.ci.name
  location                          = azurerm_resource_group.ci.location
  account_tier                      = "Standard"
  account_replication_type          = "ZRS"
  min_tls_version                   = "TLS1_2"
  https_traffic_only_enabled        = true
  shared_access_key_enabled         = false
  default_to_oauth_authentication   = true
  allow_nested_items_to_be_public   = false
  infrastructure_encryption_enabled = true

  # The access layer is the one owner of the account's protection settings.
  blob_properties {
    versioning_enabled  = true
    change_feed_enabled = true
    delete_retention_policy {
      days = var.state_version_retention_days
    }
    container_delete_retention_policy {
      days = var.state_version_retention_days
    }
    # Point-in-time restore must end before soft delete does.
    restore_policy {
      days = var.state_version_retention_days - 1
    }
  }

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_management_lock" "state" {
  name       = "state-cannot-delete"
  scope      = azurerm_storage_account.state.id
  lock_level = "CanNotDelete"
  notes      = "Infrastructure state; managed by the access layer."
}

resource "azurerm_storage_container" "state" {
  for_each              = toset(["access", "workload"])
  name                  = "tfstate-${each.key}"
  storage_account_id    = azurerm_storage_account.state.id
  container_access_type = "private"
}

locals {
  state_roles = {
    plan  = "Storage Blob Data Reader"
    apply = "Storage Blob Data Contributor"
  }
}

resource "azurerm_role_assignment" "state" {
  for_each             = local.state_roles
  scope                = "${azurerm_storage_account.state.id}/blobServices/default/containers/${azurerm_storage_container.state["workload"].name}"
  role_definition_name = each.value
  principal_id         = azurerm_user_assigned_identity.ci[each.key].principal_id
  principal_type       = "ServicePrincipal"
}
