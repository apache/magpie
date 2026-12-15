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

# Values for the GitHub environments: AZURE_TENANT_ID and
# AZURE_SUBSCRIPTION_ID in both, AZURE_PLAN_CLIENT_ID as a variable of the
# plan environment, AZURE_APPLY_CLIENT_ID of the apply environment. None of
# them is a secret.

output "tenant_id" {
  value = azurerm_user_assigned_identity.ci["plan"].tenant_id
}

output "plan_client_id" {
  value = azurerm_user_assigned_identity.ci["plan"].client_id
}

output "apply_client_id" {
  value = azurerm_user_assigned_identity.ci["apply"].client_id
}

output "state_storage_account" {
  value = azurerm_storage_account.state.name
}
