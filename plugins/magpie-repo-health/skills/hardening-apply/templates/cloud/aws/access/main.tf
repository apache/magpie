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

# Access layer: GitHub OIDC federation, the plan and apply roles and their
# trust. An administrator applies this layer through single sign-on; CI never
# does, so the apply role cannot widen its own trust or permissions.

provider "aws" {
  region = var.aws_region
}

data "aws_partition" "current" {}
data "aws_caller_identity" "current" {}

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.existing_oidc_provider_arn == null ? 1 : 0
  url            = local.github_issuer
  client_id_list = ["sts.amazonaws.com"]
}

locals {
  oidc_provider_arn = coalesce(var.existing_oidc_provider_arn, one(aws_iam_openid_connect_provider.github[*].arn))
  oidc_host         = "token.actions.githubusercontent.com"
  role_names        = { for purpose in keys(local.github_environments) : purpose => "${var.name_prefix}-${purpose}" }
  role_arns = {
    for purpose, name in local.role_names :
    purpose => "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:role/${name}"
  }
  workload_state_prefix = "workload/"
}

# One trust document per role: exact audience, exact environment subject and
# both numeric IDs, all in StringEquals, in a single statement so no broader
# alternative exists.
data "aws_iam_policy_document" "trust" {
  for_each = local.github_environments

  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.oidc_provider_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:sub"
      values   = local.github_subjects[each.key]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:repository_id"
      values   = [var.github_repository_id]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:repository_owner_id"
      values   = [var.github_owner_id]
    }
  }
}

resource "aws_iam_role" "ci" {
  for_each             = local.github_environments
  name                 = local.role_names[each.key]
  description          = "GitHub Actions ${each.key} for ${var.github_repository}, environment ${each.value}"
  assume_role_policy   = data.aws_iam_policy_document.trust[each.key].json
  max_session_duration = var.session_seconds
}

# Plan: read the workload state without touching its lock, and read the
# workload's resources. No write anywhere.
data "aws_iam_policy_document" "plan_state" {
  statement {
    sid       = "ListStatePrefix"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.state.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["${local.workload_state_prefix}*"]
    }
  }
  statement {
    sid       = "ReadWorkloadState"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.state.arn}/${local.workload_state_prefix}*"]
  }
  statement {
    sid       = "DecryptState"
    actions   = ["kms:Decrypt"]
    resources = [aws_kms_key.state.arn]
  }
  statement {
    sid       = "NoStateWrites"
    effect    = "Deny"
    actions   = ["s3:PutObject", "s3:DeleteObject", "s3:DeleteObjectVersion"]
    resources = ["${aws_s3_bucket.state.arn}/*"]
  }
}

# Apply: write the workload state and its lock file only.
data "aws_iam_policy_document" "apply_state" {
  statement {
    sid       = "ListStatePrefix"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.state.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["${local.workload_state_prefix}*"]
    }
  }
  statement {
    sid       = "WriteWorkloadStateAndLock"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.state.arn}/${local.workload_state_prefix}*"]
  }
  statement {
    sid       = "EncryptState"
    actions   = ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey"]
    resources = [aws_kms_key.state.arn]
  }
}

# Both roles: no changes to the access layer, the state bucket's protection
# or old state versions, and nothing from the denied list.
data "aws_iam_policy_document" "guardrails" {
  statement {
    sid     = "NoAccessLayerChanges"
    effect  = "Deny"
    actions = ["iam:*"]
    resources = concat(
      values(local.role_arns),
      [local.oidc_provider_arn],
    )
  }
  statement {
    sid    = "NoStateProtectionChanges"
    effect = "Deny"
    actions = [
      "s3:DeleteBucket*",
      "s3:DeleteObjectVersion",
      "s3:PutBucket*",
      "s3:PutEncryptionConfiguration",
      "s3:PutLifecycleConfiguration",
    ]
    resources = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
  }
  statement {
    sid    = "NoStateKeyChanges"
    effect = "Deny"
    actions = [
      "kms:CreateGrant",
      "kms:DisableKey*",
      "kms:PutKeyPolicy",
      "kms:ScheduleKeyDeletion",
      "kms:UpdateKeyDescription",
    ]
    resources = [aws_kms_key.state.arn]
  }
  dynamic "statement" {
    for_each = length(var.denied_actions) > 0 ? [1] : []
    content {
      sid       = "UnusedServicesAndStaticCredentials"
      effect    = "Deny"
      actions   = var.denied_actions
      resources = ["*"]
    }
  }
}

resource "aws_iam_role_policy" "state" {
  for_each = local.github_environments
  name     = "state"
  role     = aws_iam_role.ci[each.key].id
  policy   = each.key == "plan" ? data.aws_iam_policy_document.plan_state.json : data.aws_iam_policy_document.apply_state.json
}

resource "aws_iam_role_policy" "workload" {
  for_each = local.github_environments
  name     = "workload"
  role     = aws_iam_role.ci[each.key].id
  policy   = each.key == "plan" ? var.plan_workload_policy_json : var.apply_workload_policy_json
}

resource "aws_iam_role_policy" "guardrails" {
  for_each = local.github_environments
  name     = "guardrails"
  role     = aws_iam_role.ci[each.key].id
  policy   = data.aws_iam_policy_document.guardrails.json
}
