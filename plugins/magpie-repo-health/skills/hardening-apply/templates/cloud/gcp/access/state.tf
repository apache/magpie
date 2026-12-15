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

# State backend: one bucket for both layers, versioned, private, with soft
# delete and optional Cloud KMS encryption. Cloud Storage locks the state with
# a lock object next to it. The CI identities reach only the workload/ prefix.

resource "google_storage_bucket" "state" {
  depends_on                  = [google_project_service.required]
  name                        = var.state_bucket_name
  location                    = var.gcp_region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }

  soft_delete_policy {
    retention_duration_seconds = 7 * 24 * 60 * 60
  }

  # The access layer is the one lifecycle owner of the state bucket.
  lifecycle_rule {
    condition {
      days_since_noncurrent_time = var.state_version_retention_days
    }
    action {
      type = "Delete"
    }
  }

  dynamic "encryption" {
    for_each = var.state_kms_key_name == null ? [] : [var.state_kms_key_name]
    content {
      default_kms_key_name = encryption.value
    }
  }

  lifecycle {
    prevent_destroy = true
  }
}

locals {
  # Object conditions also have to admit the bucket itself, where the
  # backend's list call is checked.
  workload_state_condition = join(" || ", [
    "resource.type == 'storage.googleapis.com/Bucket'",
    "resource.name.startsWith('projects/_/buckets/${var.state_bucket_name}/objects/workload/')",
  ])

  # Plan reads the workload state and never writes it or its lock; apply
  # writes both. Neither can change the bucket or its protection.
  state_roles = {
    plan  = "roles/storage.objectViewer"
    apply = "roles/storage.objectUser"
  }
}

resource "google_storage_bucket_iam_member" "state" {
  for_each = local.state_roles
  bucket   = google_storage_bucket.state.name
  role     = each.value
  member   = "serviceAccount:${google_service_account.ci[each.key].email}"

  condition {
    title      = "workload-state-only"
    expression = local.workload_state_condition
  }
}
