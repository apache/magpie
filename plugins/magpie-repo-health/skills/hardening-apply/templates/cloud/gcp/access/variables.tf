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

variable "gcp_project_id" {
  description = "Project that holds the federation, the CI service accounts and the state bucket."
  type        = string
}

variable "gcp_region" {
  description = "Location of the state bucket and the provider's default region."
  type        = string
}

variable "name_prefix" {
  description = "Prefix for the service account IDs (at most 24 characters, so the IDs stay within 30)."
  type        = string
  default     = "ci-cloud"
}

variable "workload_identity_pool_id" {
  description = "ID of the Workload Identity pool for GitHub Actions."
  type        = string
  default     = "github-actions"
}

variable "state_bucket_name" {
  description = "Globally unique name of the state bucket."
  type        = string
}

variable "state_kms_key_name" {
  description = "Cloud KMS key for the state bucket; null keeps Google-managed encryption at rest."
  type        = string
  default     = null
}

variable "state_version_retention_days" {
  description = "Days a superseded state version stays recoverable."
  type        = number
  default     = 90
}

variable "plan_project_roles" {
  description = "Read-only roles the plan service account needs on the project for the workload's resources (viewer roles of the services it declares)."
  type        = list(string)
}

variable "apply_project_roles" {
  description = "Roles, ideally custom ones, with the write permissions the workload layer needs; no owner, editor or admin roles."
  type        = list(string)
  validation {
    # Roles that can widen the identity's own access: basic roles, IAM and
    # resource-manager administration, service-account impersonation or keys,
    # workload identity pools and organization policies.
    condition = alltrue([
      for role in var.apply_project_roles : !(
        contains([
          "roles/owner",
          "roles/editor",
          "roles/iam.securityAdmin",
          "roles/iam.roleAdmin",
          "roles/iam.organizationRoleAdmin",
          "roles/iam.serviceAccountAdmin",
          "roles/iam.serviceAccountKeyAdmin",
          "roles/iam.serviceAccountTokenCreator",
          "roles/iam.serviceAccountUser",
          "roles/iam.workloadIdentityUser",
          "roles/iam.workloadIdentityPoolAdmin",
          "roles/orgpolicy.policyAdmin",
        ], role)
        || can(regex("^roles/(iam|resourcemanager)\\.[A-Za-z]*[Aa]dmin$", role))
      )
    ])
    error_message = "The apply identity gets roles for the workload's resources, never a basic role or one that administers IAM, service accounts, workload identity pools, projects or organization policies."
  }
}

variable "deny_service_account_key_creation" {
  description = "Enforce the iam.disableServiceAccountKeyCreation constraint on the project, so no static key can be minted for any identity."
  type        = bool
  default     = true
}
