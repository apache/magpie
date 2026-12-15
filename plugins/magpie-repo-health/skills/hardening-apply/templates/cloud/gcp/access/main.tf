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
# TEMPLATE: Google Cloud access layer, applied by a cloud administrator
# through single sign-on after review. Replace every <placeholder>.
# The state bucket is bootstrapped once by the administrator, then used
# by both layers through the GCS backend with versioning and encryption.

terraform {
  required_version = ">= 1.10"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }

  backend "gcs" {
    bucket = "<state-bucket>"
    prefix = "cloud/access"
  }
}

provider "google" {
  project = "<project-id>"
  region  = "<gcp-region>"
}

locals {
  project           = "<project-id>"
  project_number    = "<project-number>"
  repository        = "<owner>/<repo>"
  plan_environment  = "<plan-environment>"
  apply_environment = "<apply-environment>"
  repository_id     = "<repository-id>"
  owner_id          = "<repository-owner-id>"
  pool_id           = "<workload-identity-pool-id>"
  provider_id       = "<workload-identity-provider-id>"
}

resource "google_project_service" "required" {
  for_each = toset([
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "sts.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "storage.googleapis.com",
  ])

  project                    = local.project
  service                    = each.value
  disable_dependent_services = false
}

resource "google_storage_bucket" "state" {
  project                     = local.project
  name                        = "<state-bucket>"
  location                    = "<state-location>"
  uniform_bucket_level_access = true

  versioning {
    enabled = true
  }

  encryption {
    default_kms_key_name = "<state-kms-key>"
  }

  depends_on = [google_project_service.required]
}

resource "google_iam_workload_identity_pool" "ci" {
  project                   = local.project
  workload_identity_pool_id = local.pool_id
  location                  = "global"
  display_name              = "GitHub Actions CI"

  depends_on = [google_project_service.required]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  project                            = local.project
  workload_identity_pool_id          = google_iam_workload_identity_pool.ci.workload_identity_pool_id
  workload_identity_pool_provider_id = local.provider_id
  display_name                       = "GitHub Actions OIDC"

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }

  attribute_mapping = {
    "google.subject"           = "assertion.sub"
    "attribute.repository"     = "assertion.repository"
    "attribute.repository_id"  = "assertion.repository_id"
    "attribute.environment"    = "assertion.environment"
    "attribute.owner_id"       = "assertion.repository_owner_id"
  }

  attribute_condition = "assertion.repository_id == '${local.repository_id}' && assertion.repository_owner_id == '${local.owner_id}'"
}

resource "google_service_account" "plan" {
  project      = local.project
  account_id   = "<plan-service-account-id>"
  display_name = "Magpie cloud plan"
}

resource "google_service_account" "apply" {
  project      = local.project
  account_id   = "<apply-service-account-id>"
  display_name = "Magpie cloud apply"
}

resource "google_service_account_iam_member" "plan" {
  service_account_id = google_service_account.plan.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://iam.googleapis.com/projects/${local.project_number}/locations/global/workloadIdentityPools/${local.pool_id}/subject/repo:${local.repository}:environment:${local.plan_environment}"
}

resource "google_service_account_iam_member" "apply" {
  service_account_id = google_service_account.apply.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://iam.googleapis.com/projects/${local.project_number}/locations/global/workloadIdentityPools/${local.pool_id}/subject/repo:${local.repository}:environment:${local.apply_environment}"
}

resource "google_project_iam_member" "plan" {
  project = local.project
  role    = "roles/viewer"
  member  = "serviceAccount:${google_service_account.plan.email}"
}

resource "google_project_iam_member" "apply_storage" {
  project = local.project
  role    = "roles/storage.admin"
  member  = "serviceAccount:${google_service_account.apply.email}"
}

resource "google_project_iam_member" "apply_service_accounts" {
  project = local.project
  role    = "roles/iam.serviceAccountAdmin"
  member  = "serviceAccount:${google_service_account.apply.email}"
}

output "plan_service_account" {
  value = google_service_account.plan.email
}

output "apply_service_account" {
  value = google_service_account.apply.email
}

output "workload_identity_provider" {
  value = google_iam_workload_identity_pool_provider.github.name
}
