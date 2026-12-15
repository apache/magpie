<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Cloud configuration templates

Scaffolding for the access and workload layers, the remote state backend and the plan and apply workflow of the repository-hardening cloud measures (H-CL-09 to H-CL-12).
The templates are drafts: copy the chosen provider's two layers, replace every `<placeholder>`, pin the real action commit SHAs and provider versions, and commit the lock files for the CI and maintainer platforms.

## Layout

| Path | Holds |
|---|---|
| `aws/access/main.tf` | GitHub OIDC provider, plan and apply roles with trust pinned to each environment and the numeric repository and owner IDs, least-privilege workload policy, and the S3 state bucket with versioning, encryption, public-access block and lockfile locking. |
| `aws/workload/main.tf` | The publishing role, trust pinned to the apply environment and numeric IDs, and the versioned, encrypted, lifecycle-managed published bucket. |
| `gcp/access/main.tf` | Workload Identity Federation pool and GitHub provider, plan and apply service accounts with environment-pinned subject bindings, project roles, and the versioned, encrypted state bucket. |
| `gcp/workload/main.tf` | The publishing service account, its apply-environment subject binding, and the versioned, retention-protected, lifecycle-managed published bucket. |
| `azure/access/main.tf` | Plan and apply user-assigned identities with GitHub federated credentials pinned to each environment, subscription roles, and the Entra-authenticated state storage account with versioning, soft delete and change feed. |
| `azure/workload/main.tf` | The publishing identity, its apply-environment federated credential, and the versioned, soft-deleted, immutable published storage account. |
| `workflows/cloud-terraform.yml` | Plan and apply workflow using Terraform: credential-free check job, plan on pull requests and main, scheduled drift plan, saved plan artifact, apply on main in the apply environment. |
| `workflows/cloud-opentofu.yml` | The same workflow using OpenTofu and its setup action. |

The HCL is shared by Terraform and OpenTofu because both read the same configuration language; the two workflows differ only in the setup action, version input and binary name (`terraform` or `tofu`).
Use one tool per module: the provider registries and lock files are not interchangeable.

## Layers and state

1. **Access layer, applied by an administrator.** An administrator runs `init`, `plan` and `apply` from their own machine through single sign-on after the change is reviewed.
   It creates the federation, the plan and apply identities, their environment-pinned trust and the state backend.
   CI never applies this layer, so the apply identity cannot change its own trust or permissions.
2. **Workload layer, planned and applied by CI.** Pull requests and pushes run a credential-free check job (`init -backend=false -lockfile=readonly` and `validate`) in both layers, then plan the workload layer in the plan environment.
   On `main`, the saved plan is uploaded and applied in the apply environment after a reviewer who did not push the change approves it.
   The weekly schedule runs `plan -detailed-exitcode` in the plan environment and fails visibly on drift without applying anything.

Both layers declare the remote backend with locking and encryption: S3 with `use_lockfile`, GCS with object versioning and default encryption, and Azure Blob with versioning, soft delete and Entra ID authentication.
Bootstrap the state bucket or storage account once from the administrator's terminal, import it into the access layer, and run the access layer against it.
The placeholder state resources in the access layer keep that bootstrap resource under the same reviewed code afterwards.

## Placeholders

Replace every `<placeholder>` in the copied files and delete the bootstrap comments that no longer apply.

| Placeholder | Meaning |
|---|---|
| `<owner>`, `<repo>` | The repository's GitHub owner and name. |
| `<repository-id>`, `<repository-owner-id>` | Numeric GitHub repository and owner IDs used in the OIDC trust conditions. |
| `<plan-environment>`, `<apply-environment>` | The two required-reviewer GitHub environments, for example `cloud-plan` and `cloud-apply`. They must differ. |
| `<access-path>`, `<workload-path>` | Repository paths of the two layers, matching `cloud.iac.access_path` and `cloud.iac.workload_path`. |
| `<aws-region>`, `<aws-account-id>`, `<state-bucket>`, `<plan-role-name>`, `<apply-role-name>`, `<publish-role-name>`, `<published-bucket>`, `<workload-bucket>`, `<apply-policy-name>`, `<publish-policy-name>` | AWS values for the access and workload layers. |
| `<project-id>`, `<project-number>`, `<gcp-region>`, `<workload-identity-pool-id>`, `<workload-identity-provider-id>`, `<state-bucket>`, `<state-location>`, `<state-kms-key>`, `<plan-service-account-id>`, `<apply-service-account-id>`, `<publish-service-account-id>`, `<published-bucket>`, `<workload-location>` | Google Cloud values for the access and workload layers. |
| `<subscription-id>`, `<tenant-id>`, `<azure-region>`, `<state-resource-group>`, `<state-storage-account>`, `<state-container>`, `<identity-resource-group>`, `<plan-identity-name>`, `<apply-identity-name>`, `<workload-resource-group>`, `<publish-identity-name>`, `<published-storage-account>`, `<published-container>` | Azure values for the access and workload layers. |
| `<terraform-version>` or `<tofu-version>` | Tool version installed in the workflow. |
| `<checkout-sha>`, `<terraform-setup-sha>` or `<tofu-setup-sha>`, `<aws-auth-sha>`, `<gcp-auth-sha>`, `<azure-login-sha>`, `<upload-artifact-sha>`, `<download-artifact-sha>` | Full 40-character commit SHAs for each action. |

Set the repository variable `CLOUD_PROVIDER` to `aws`, `gcp` or `azure` and define the provider login variables on both environments: `CLOUD_PLAN_ROLE_ARN` and `CLOUD_APPLY_ROLE_ARN` with `CLOUD_AWS_REGION` for AWS; `CLOUD_PLAN_WORKLOAD_IDENTITY_PROVIDER`, `CLOUD_APPLY_WORKLOAD_IDENTITY_PROVIDER`, `CLOUD_PLAN_SERVICE_ACCOUNT` and `CLOUD_APPLY_SERVICE_ACCOUNT` for Google Cloud; `CLOUD_PLAN_CLIENT_ID`, `CLOUD_APPLY_CLIENT_ID`, `CLOUD_TENANT_ID` and `CLOUD_SUBSCRIPTION_ID` for Azure.
The plan environment needs a reviewer, the apply environment needs required reviewers on `main`, and the apply environment must prevent self-review.
Azure's federated identity credential matches the exact subject; numeric repository and owner IDs are enforced only where the tenant supports claims-matching expressions.

Commit the provider lock files for the CI and maintainer platforms, for example `terraform providers lock -platform=linux_amd64 -platform=darwin_arm64 -platform=darwin_amd64` or `tofu providers lock` with the same platforms, and keep `-lockfile=readonly` in CI.
The workflow template uses `Cloud infrastructure` as its name; name the copied file `cloud.yml` or update the workflow path in the triggers.
