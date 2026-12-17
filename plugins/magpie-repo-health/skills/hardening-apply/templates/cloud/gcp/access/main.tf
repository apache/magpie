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

# Access layer: Workload Identity Federation with GitHub, the plan and apply
# service accounts and who may impersonate them. An administrator applies
# this layer through single sign-on; CI never does, so the apply identity
# cannot widen its own trust or permissions.

provider "google" {
  project = var.gcp_project_id
  region  = var.gcp_region
}

# The APIs federation, impersonation and the state bucket need; a fresh
# project has STS and IAM Credentials off, and the token exchange fails
# without them. Destroying this layer leaves them on.
resource "google_project_service" "required" {
  for_each = toset([
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "sts.googleapis.com",
    "storage.googleapis.com",
  ])
  project            = var.gcp_project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_iam_workload_identity_pool" "github" {
  depends_on                = [google_project_service.required]
  workload_identity_pool_id = var.workload_identity_pool_id
  display_name              = "GitHub Actions"
  description               = "GitHub Actions of ${var.github_repository}"
}

# The provider admits only tokens of this repository and owner, by numeric ID,
# and only from the two environments; each service account then admits one
# exact subject.
resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  display_name                       = "GitHub Actions OIDC"

  oidc {
    issuer_uri = local.github_issuer
  }

  attribute_mapping = {
    "google.subject"                = "assertion.sub"
    "attribute.repository_id"       = "assertion.repository_id"
    "attribute.repository_owner_id" = "assertion.repository_owner_id"
    "attribute.environment"         = "assertion.environment"
  }

  attribute_condition = join(" && ", [
    "assertion.repository_id == '${var.github_repository_id}'",
    "assertion.repository_owner_id == '${var.github_owner_id}'",
    "assertion.environment in ['${var.plan_environment}', '${var.apply_environment}']",
  ])
}

resource "google_service_account" "ci" {
  depends_on   = [google_project_service.required]
  for_each     = local.github_environments
  account_id   = "${var.name_prefix}-${each.key}"
  display_name = "GitHub Actions ${each.key} for ${var.github_repository}, environment ${each.value}"
}

locals {
  # (purpose, subject) pairs: each service account trusts only the exact
  # subjects of its own environment.
  impersonation = merge([
    for purpose, subjects in local.github_subjects : {
      for subject in subjects : "${purpose}/${subject}" => { purpose = purpose, subject = subject }
    }
  ]...)

  project_roles = merge(
    { for role in var.plan_project_roles : "plan/${role}" => { purpose = "plan", role = role } },
    { for role in var.apply_project_roles : "apply/${role}" => { purpose = "apply", role = role } },
  )
}

resource "google_service_account_iam_member" "workload_identity_user" {
  for_each           = local.impersonation
  service_account_id = google_service_account.ci[each.value.purpose].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/subject/${each.value.subject}"
}

resource "google_project_iam_member" "ci" {
  for_each = local.project_roles
  project  = var.gcp_project_id
  role     = each.value.role
  member   = "serviceAccount:${google_service_account.ci[each.value.purpose].email}"
}

# No identity in the project can get a static key.
resource "google_project_organization_policy" "no_service_account_keys" {
  count      = var.deny_service_account_key_creation ? 1 : 0
  project    = var.gcp_project_id
  constraint = "iam.disableServiceAccountKeyCreation"

  boolean_policy {
    enforced = true
  }
}
