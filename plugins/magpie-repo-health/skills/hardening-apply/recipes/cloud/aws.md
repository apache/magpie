<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# AWS cloud draft recipes

Each section is one draft recipe for an H-CL gap. The draft tool extracts the
fenced code block into the target file, marks its layer, and orders access
layer drafts before workload layer drafts. Magpie never runs `terraform` or
`tofu plan` or `apply`; an administrator applies the access layer through
single sign-on, and the reviewed workflow applies the workload layer.

## H-CL-01: Remove static CI credentials

Layer: access
Target: cloud/access/h-cl-01-federation.tf
Format: hcl

Draft OIDC federation and the environment-pinned plan and apply roles instead
of an IAM user or long-lived access key. Confirm the old keys with the
administrator and retire them only after a workflow has used the role.

```hcl
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "github_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_repository}:environment:${var.apply_environment}"]
    }
  }
}

resource "aws_iam_role" "apply" {
  name                 = "${var.name_prefix}-apply"
  assume_role_policy   = data.aws_iam_policy_document.github_trust.json
  max_session_duration = var.session_seconds
}
```

## H-CL-02: Bind trust to one repository and environment

Layer: access
Target: cloud/access/h-cl-02-trust-pins.tf
Format: hcl

Tighten the assumption policy to exact `StringEquals` conditions for the
audience, one environment subject, and both numeric GitHub IDs. Remove every
broader `StringLike` or repository-only statement.

```hcl
data "aws_iam_policy_document" "pinned_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_repository}:environment:${var.apply_environment}"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:repository_id"
      values   = [var.github_repository_id]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:repository_owner_id"
      values   = [var.github_owner_id]
    }
  }
}
```

## H-CL-03: Separate identities by purpose

Layer: access
Target: cloud/access/h-cl-03-purpose-roles.tf
Format: hcl

Give each CI purpose its own role and explicit actions on the resources it
writes. Replace a shared role or service-wide wildcard with the narrow list
the job actually uses.

```hcl
resource "aws_iam_role" "publish" {
  name               = "${var.name_prefix}-publish"
  assume_role_policy = data.aws_iam_policy_document.publish_trust.json
}

data "aws_iam_policy_document" "publish_workload" {
  statement {
    sid       = "PublishWorkload"
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.workload.arn}/releases/*"]
  }
}

resource "aws_iam_role_policy" "publish" {
  name   = "publish-workload"
  role   = aws_iam_role.publish.id
  policy = data.aws_iam_policy_document.publish_workload.json
}
```

## H-CL-04: Exclude unused services

Layer: access
Target: cloud/access/h-cl-04-denies.tf
Format: hcl

Add an explicit deny for services and credential-minting actions the workload
never uses. Keep the list narrow and resource scoped where the action allows
it; AWS also supports a narrower permissions boundary instead of `"*"`.

```hcl
data "aws_iam_policy_document" "unused_services" {
  statement {
    sid       = "UnusedServices"
    effect    = "Deny"
    actions   = var.denied_actions
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "unused_services" {
  for_each = toset(["plan", "apply"])
  name     = "unused-services"
  role     = aws_iam_role.ci[each.key].id
  policy   = data.aws_iam_policy_document.unused_services.json
}
```

## H-CL-05: Match session length to job duration

Layer: access
Target: cloud/access/h-cl-05-session-limit.tf
Format: hcl

Set the role session to the longest job that uses the identity, within AWS's
3600 to 43200 second range, and match the workflow's
`role-duration-seconds`.

```hcl
variable "session_seconds" {
  description = "Maximum session of the CI roles, matching the longest job."
  type        = number
  default     = 3600
  validation {
    condition     = var.session_seconds >= 3600 && var.session_seconds <= 43200
    error_message = "AWS accepts 3600 to 43200 seconds."
  }
}

resource "aws_iam_role" "ci" {
  for_each             = local.github_environments
  name                 = local.role_names[each.key]
  assume_role_policy   = data.aws_iam_policy_document.trust[each.key].json
  max_session_duration = var.session_seconds
}
```

## H-CL-06: Restrict CI version deletion and protection changes

Layer: access
Target: cloud/access/h-cl-06-ci-grants.tf
Format: hcl

Remove permission to delete versions or change storage protection from the CI
roles, and keep an explicit deny as a guardrail. The workload layer recipe
declares the bucket protection itself.

```hcl
data "aws_iam_policy_document" "no_protection_changes" {
  statement {
    sid    = "NoVersionDeleteOrProtectionChanges"
    effect = "Deny"
    actions = [
      "s3:DeleteObjectVersion",
      "s3:PutBucketVersioning",
      "s3:PutBucketObjectLockConfiguration",
      "s3:PutLifecycleConfiguration",
      "s3:BypassGovernanceRetention",
    ]
    resources = [aws_s3_bucket.workload.arn, "${aws_s3_bucket.workload.arn}/*"]
  }
}

resource "aws_iam_role_policy" "no_protection_changes" {
  for_each = local.github_environments
  name     = "no-protection-changes"
  role     = aws_iam_role.ci[each.key].id
  policy   = data.aws_iam_policy_document.no_protection_changes.json
}
```

## H-CL-06: Protect published storage in the workload layer

Layer: workload
Target: cloud/workload/h-cl-06-storage.tf
Format: hcl

Declare versioning, Object Lock retention, KMS encryption, public access block
and TLS-only policy in the workload layer so CI cannot shorten retention.
Apply this layer after the access layer guardrail is in place.

```hcl
resource "aws_s3_bucket_versioning" "workload" {
  bucket = aws_s3_bucket.workload.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_object_lock_configuration" "workload" {
  bucket              = aws_s3_bucket.workload.id
  object_lock_enabled = "Enabled"
  rule {
    default_retention {
      mode = "GOVERNANCE"
      days = var.retention_days
    }
  }
}

resource "aws_s3_bucket_public_access_block" "workload" {
  bucket                  = aws_s3_bucket.workload.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "workload" {
  bucket = aws_s3_bucket.workload.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "aws:kms"
    }
  }
}
```

## H-CL-07: Retire idle identities and credentials

Layer: access
Target: cloud/access/h-cl-07-retire-idle.tf
Format: hcl

Remove the idle role and its policies from the configuration. Keep the
`removed` block without destroying the live role until the administrator has
confirmed it is unused and retired the associated keys.

```hcl
removed {
  from = aws_iam_role.idle
  lifecycle {
    destroy = false
  }
}

# Ask the administrator to delete any access keys and inline policies of the
# retired IAM user or role before removing its remaining declarations.
```

## H-CL-08: Match the repository's OIDC subject

Layer: access
Target: cloud/access/h-cl-08-subject.tf
Format: hcl

Replace a stale subject condition with the repository's effective subject
format. When the repository uses its custom template, keep the numeric IDs in
the `StringEquals` conditions shown here and update only the subject value.

```hcl
locals {
  apply_subject = "repo:${var.github_repository}:environment:${var.apply_environment}"
}

data "aws_iam_policy_document" "apply_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = [local.apply_subject]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:repository_id"
      values   = [var.github_repository_id]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:repository_owner_id"
      values   = [var.github_owner_id]
    }
  }
}
```

## H-CL-09: Declare the access layer in code

Layer: access
Target: cloud/access/h-cl-09-scaffold.tf
Format: hcl

Pin the provider and declare the access layer from the access template. Commit
the lock file generated for the CI and maintainer platforms; the workload layer
recipe follows in the same change.

```hcl
terraform {
  required_version = ">= 1.9"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}
```

## H-CL-09: Declare the workload layer in code

Layer: workload
Target: cloud/workload/h-cl-09-scaffold.tf
Format: hcl

Pin the same provider in the workload layer so its lock file covers the CI and
maintainer platforms. Keep publishing resources in this layer and the access
resources in the access layer.

```hcl
terraform {
  required_version = ">= 1.9"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}
```

## H-CL-10: Separate plan and apply trust

Layer: access
Target: cloud/access/h-cl-10-plan-apply-trust.tf
Format: hcl

Give the plan and apply identities their own roles, each trusting exactly its
own environment. The workflow template adds the `cloud-plan` and `cloud-apply`
review environments and keeps apply on the default branch.

```hcl
locals {
  github_environments = {
    plan  = var.plan_environment
    apply = var.apply_environment
  }
  github_subjects = {
    for purpose, environment in local.github_environments :
    purpose => "repo:${var.github_repository}:environment:${environment}"
  }
}

data "aws_iam_policy_document" "trust" {
  for_each = local.github_environments
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = [local.github_subjects[each.key]]
    }
  }
}
```

## H-CL-11: Protect infrastructure state

Layer: access
Target: cloud/access/h-cl-11-state.tf
Format: hcl

Store state in an encrypted, versioned S3 bucket with a lock file, and keep
state writes off the plan role. Apply this layer once from the administrator's
single sign-on session, then migrate to the remote backend.

```hcl
resource "aws_kms_key" "state" {
  description             = "Terraform and OpenTofu state encryption"
  enable_key_rotation     = true
  deletion_window_in_days = 30
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration {
    status = "Enabled"
  }
}

terraform {
  backend "s3" {
    key          = "workload/terraform.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}
```

## H-CL-12: Detect drift on a schedule

Layer: workload
Target: .github/workflows/h-cl-12-drift.yml
Format: yaml

Schedule a read-only plan in the plan environment and fail visibly when the
exit code shows a difference. The scheduled job never logs in as the apply
identity and never reaches an apply step.

```yaml
name: cloud-drift

on:
  schedule:
    - cron: "17 6 * * 1"
  workflow_dispatch:

permissions: {}

jobs:
  drift:
    runs-on: ubuntu-latest
    environment: cloud-plan
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1
      - name: Plan for drift
        run: terraform -chdir=cloud/workload plan -lock=false -detailed-exitcode
```
