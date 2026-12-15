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
# TEMPLATE: Google Cloud workload layer, planned by CI with the plan
# identity and applied by CI after approval with the apply identity.
# Replace every <placeholder>. CI never applies the access layer.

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
    prefix = "cloud/workload"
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
  apply_environment = "<apply-environment>"
  repository_id     = "<repository-id>"
  owner_id          = "<repository-owner-id>"
  pool_id           = "<workload-identity-pool-id>"
}

resource "google_service_account" "publish" {
  project      = local.project
  account_id   = "<publish-service-account-id>"
  display_name = "Magpie cloud publish"
}

resource "google_service_account_iam_member" "publish" {
  service_account_id = google_service_account.publish.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://iam.googleapis.com/projects/${local.project_number}/locations/global/workloadIdentityPools/${local.pool_id}/subject/repo:${local.repository}:environment:${local.apply_environment}"
}

resource "google_storage_bucket" "published" {
  project                     = local.project
  name                        = "<published-bucket>"
  location                    = "<workload-location>"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }

  retention_policy {
    is_locked        = true
    retention_period = 2592000
  }

  soft_delete_policy {
    retention_duration_seconds = 604800
  }

  lifecycle_rule {
    action {
      type = "Delete"
    }

    condition {
      age               = 365
      num_newer_versions = 10
    }
  }

  encryption {
    default_kms_key_name = "<state-kms-key>"
  }
}

resource "google_storage_bucket_iam_member" "publish" {
  bucket = google_storage_bucket.published.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.publish.email}"
}

resource "google_storage_bucket_iam_member" "publish_read" {
  bucket = google_storage_bucket.published.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.publish.email}"
}

output "publish_service_account" {
  value = google_service_account.publish.email
}

output "published_bucket" {
  value = google_storage_bucket.published.name
}
