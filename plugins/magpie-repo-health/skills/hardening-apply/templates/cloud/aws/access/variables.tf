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

variable "aws_region" {
  description = "Region of the state bucket and the provider's default region."
  type        = string
}

variable "name_prefix" {
  description = "Prefix for the names of the roles, the state bucket and the KMS key alias."
  type        = string
  default     = "ci-cloud"
}

variable "state_bucket_name" {
  description = "Globally unique name of the state bucket."
  type        = string
}

variable "state_version_retention_days" {
  description = "Days a superseded state version stays recoverable."
  type        = number
  default     = 90
}

variable "existing_oidc_provider_arn" {
  description = "ARN of the account's GitHub OIDC provider when it already exists (an account holds one per issuer); null creates it."
  type        = string
  default     = null
}

variable "session_seconds" {
  description = "Maximum session of both roles; AWS accepts 3600 to 43200. Keep it at the longest job, and set the workflow's role-duration-seconds to match."
  type        = number
  default     = 3600
  validation {
    condition     = var.session_seconds >= 3600 && var.session_seconds <= 43200
    error_message = "AWS accepts 3600 to 43200 seconds."
  }
}

variable "plan_workload_policy_json" {
  description = "Read-only IAM policy for the workload layer's resources (describe, get and list on the services it declares, nothing else)."
  type        = string
}

variable "apply_workload_policy_json" {
  description = "IAM policy with the explicit write actions and resource ARNs the workload layer needs; no service-wide wildcards."
  type        = string
}

variable "denied_actions" {
  description = "Actions denied to both CI roles whatever another policy grants: services the workload does not use, and every way to mint a static credential."
  type        = list(string)
  default = [
    "account:*",
    "organizations:*",
    "iam:CreateAccessKey",
    "iam:CreateLoginProfile",
    "iam:CreateServiceSpecificCredential",
    "iam:CreateUser",
    "iam:UploadSSHPublicKey",
    "iam:UploadSigningCertificate",
  ]
}
