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

# GitHub side of the OIDC trust, shared verbatim by every provider's access
# layer. Each identity trusts exactly one GitHub environment of one
# repository; the numeric IDs pin the trust to that repository even after a
# rename, a transfer or a re-creation under the same name.

variable "github_repository" {
  description = "The repository that runs the plan and apply workflow, as owner/name."
  type        = string
  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repository))
    error_message = "Use owner/name, without wildcards."
  }
}

variable "github_repository_id" {
  description = "Numeric ID of the repository (gh api repos/OWNER/NAME --jq .id)."
  type        = string
  validation {
    condition     = can(regex("^[0-9]+$", var.github_repository_id))
    error_message = "The repository ID is a number."
  }
}

variable "github_owner_id" {
  description = "Numeric ID of the repository owner (gh api repos/OWNER/NAME --jq .owner.id)."
  type        = string
  validation {
    condition     = can(regex("^[0-9]+$", var.github_owner_id))
    error_message = "The owner ID is a number."
  }
}

variable "plan_environment" {
  description = "GitHub environment of the plan job; the plan identity trusts only this environment."
  type        = string
  default     = "cloud-plan"
}

variable "apply_environment" {
  description = "GitHub environment of the apply job; the apply identity trusts only this environment."
  type        = string
  default     = "cloud-apply"
  validation {
    condition     = var.apply_environment != var.plan_environment
    error_message = "Plan and apply need two different environments."
  }
}

variable "subject_format" {
  description = <<-EOT
    OIDC subject the trust accepts: "repo" for GitHub's default
    repo:OWNER/NAME:environment:ENV, "ids" for a repository whose subject
    template is customised to repository_owner_id, repository_id and
    environment, "both" while switching from one to the other.
  EOT
  type        = string
  default     = "repo"
  validation {
    condition     = contains(["repo", "ids", "both"], var.subject_format)
    error_message = "Use repo, ids or both."
  }
}

locals {
  github_issuer = "https://token.actions.githubusercontent.com"

  github_environments = {
    plan  = var.plan_environment
    apply = var.apply_environment
  }

  # One exact subject per accepted format, never a wildcard.
  github_subjects = {
    for purpose, environment in local.github_environments : purpose => concat(
      contains(["repo", "both"], var.subject_format) ? ["repo:${var.github_repository}:environment:${environment}"] : [],
      contains(["ids", "both"], var.subject_format) ? ["repository_owner_id:${var.github_owner_id}:repository_id:${var.github_repository_id}:environment:${environment}"] : [],
    )
  }
}
