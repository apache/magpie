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
  description = "Days a deleted or superseded state blob, or a deleted container, stays recoverable; point-in-time restore reaches one day less."
  type        = number
  default     = 90

  validation {
    condition     = var.state_version_retention_days >= 2 && var.state_version_retention_days <= 365
    error_message = "Use 2 to 365 days: soft delete allows up to 365, and point-in-time restore needs at least one day less."
  }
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
      if contains([
        "owner",
        "contributor",
        "user access administrator",
        "role based access control administrator",
        "managed identity contributor",
        "managed identity operator",
      ], lower(trimspace(assignment.role)))
    ]) == 0
    error_message = "The apply identity gets roles for the workload's resources, never Owner, Contributor, an access-administration role or a managed-identity role."
  }
  validation {
    # The scope must be narrower than a subscription and must not hold the CI
    # identities or the state account, whose resource group is resource_group_name.
    condition = length([
      for assignment in var.apply_role_assignments : assignment
      if trimsuffix(lower(trimspace(assignment.scope)), "/") == ""
      || can(regex("^/subscriptions/[^/]+$", trimsuffix(lower(trimspace(assignment.scope)), "/")))
      || strcontains(lower(assignment.scope), "/providers/microsoft.management/")
      || can(regex("/resourcegroups/${lower(var.resource_group_name)}(/|$)", lower(assignment.scope)))
    ]) == 0
    error_message = "Each apply scope is a resource group or resource of the workload, never the tenant root, a management group, a whole subscription or the CI resource group that holds the identities and the state account."
  }
}
