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

variable "azure_subscription_id" {
  description = "Subscription that holds the CI identities and the state storage account."
  type        = string
}

variable "azure_location" {
  description = "Region of the resource group, the identities and the state storage account."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group created for the CI identities and the state."
  type        = string
  default     = "ci-cloud"
}

variable "name_prefix" {
  description = "Prefix for the names of the managed identities."
  type        = string
  default     = "ci-cloud"
}

variable "state_storage_account_name" {
  description = "Globally unique name of the state storage account (3 to 24 lowercase letters and digits)."
  type        = string
}

variable "state_version_retention_days" {
  description = "Days a deleted or superseded state blob, or a deleted container, stays recoverable."
  type        = number
  default     = 90
}

variable "plan_role_assignments" {
  description = "Read-only roles the plan identity needs for the workload's resources, each with its narrowest scope."
  type = list(object({
    role  = string
    scope = string
  }))
}

variable "apply_role_assignments" {
  description = "Roles, ideally custom ones, with the write actions the workload layer needs, each with its narrowest scope; no Owner, Contributor or User Access Administrator."
  type = list(object({
    role  = string
    scope = string
  }))
  validation {
    condition = length([
      for assignment in var.apply_role_assignments : assignment
      if contains(["Owner", "Contributor", "User Access Administrator", "Role Based Access Control Administrator"], assignment.role)
    ]) == 0
    error_message = "The apply identity gets roles for the workload's resources, never Owner, Contributor or an access-administration role."
  }
}
