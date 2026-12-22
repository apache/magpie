<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Cloud configuration templates

Starting points for the cloud resources CI depends on, as Terraform or OpenTofu code,
for the configuration-as-code measures H-CL-09 to H-CL-12 and the trust measures H-CL-01 to H-CL-08.
The audit-logging measures H-CL-13 to H-CL-15 have no template here: `repo-hardening-apply-cloud` drafts them into the access layer from the [provider recipes](../../recipes/cloud/).
Magpie drafts from these templates and never runs `plan` or `apply`.

## Layout

| Path | Holds | Applied by |
|---|---|---|
| `<provider>/access/` | GitHub OIDC federation, the plan and apply identities and their trust, the state backend | a cloud administrator from their own machine, through single sign-on, after the PR is reviewed and merged |
| `<provider>/workload/` | everything CI manages: storage that receives published content, CDN, the identities workflows use to publish | the workflow's apply job, after approval in the apply environment |
| `workflows/cloud-<provider>.yml` | the check, plan, apply and drift jobs | GitHub Actions |

`<provider>` is `aws`, `gcp` or `azure`.
Copy one provider's layers to `cloud/access/` and `cloud/workload/` of the repository, and its workflow to `.github/workflows/cloud.yml`.

Those directories and the environments `cloud-plan` and `cloud-apply` are defaults.
To use others, change them in the copied files, nowhere else:

- the layer directories in the workflow's `paths:` filters and its `ACCESS_DIR` and `WORKLOAD_DIR` variables;
- the environment names in the workflow's `environment:` lines and its header comment, and the access layer's `plan_environment` and `apply_environment` inputs;
- the directories in the `providers lock` commands below.

The repository is the access layer's `github_repository` input; the workflow itself names no repository.

The apply identity cannot change its own trust or permissions, because those live in the access layer, which CI never applies.

## Identities and trust

Each provider gets a plan identity and an apply identity, each trusting exactly one GitHub environment of one repository:

- the plan identity trusts `cloud-plan`, reads the workload's resources and the workload state, and cannot write the state or its lock;
- the apply identity trusts `cloud-apply`, writes the workload's resources and the workload state, and nothing in the access layer.

| Provider | Identity | Trust pinned by | State backend |
|---|---|---|---|
| AWS | IAM roles assumed with `AssumeRoleWithWebIdentity` | exact `sub` for the environment, `aud`, numeric `repository_id` and `repository_owner_id`, all `StringEquals` | S3 bucket with versioning, KMS encryption, public access blocked, TLS only, S3-native lock file |
| Google Cloud | service accounts impersonated through Workload Identity Federation | the provider's attribute condition on numeric `repository_id`, `repository_owner_id` and the plan and apply environments; one exact subject per service account | Cloud Storage bucket with versioning, soft delete, public access prevention, optional Cloud KMS key, native lock object |
| Azure | user-assigned managed identities with federated credentials | exact subject per environment; numeric IDs only through a customised subject (below) | storage account with blob versioning, blob and container soft delete, point-in-time restore, infrastructure encryption, no account keys, a delete lock, blob-lease locking |

No identity has a static key: AWS and Google Cloud roles are reached only through OIDC,
Google Cloud also enforces `iam.disableServiceAccountKeyCreation` on the project,
and Azure managed identities cannot hold a secret or certificate.
Setting that constraint needs the Organization Policy Administrator role (`roles/orgpolicy.policyAdmin`), granted on the organization;
an administrator without it sets `deny_service_account_key_creation = false` and asks the organization to enforce the constraint instead.
Both AWS roles are denied the actions that mint static credentials.

The access layer reads the GitHub side from `github_repository`, `github_repository_id` and `github_owner_id`:

```bash
gh api repos/OWNER/NAME --jq '.id, .owner.id'
```

`subject_format` chooses the subject the trust accepts:
`repo` for GitHub's default `repo:OWNER/NAME:environment:ENV`,
`ids` after the repository's OIDC subject template is customised to `repository_owner_id`, `repository_id` and `environment`,
and `both` while switching from one to the other.
On Azure, `ids` is the only way to pin the numeric IDs.

The plan and apply identities get the workload's permissions from the access layer's inputs
(`plan_workload_policy_json` and `apply_workload_policy_json` on AWS, `plan_project_roles` and `apply_project_roles` on Google Cloud, `plan_role_assignments` and `apply_role_assignments` on Azure).
They have no default: list the read and write actions the workload layer needs, and no service-wide wildcard.

## Terraform or OpenTofu

The modules are shared by both tools.
The one difference is `versions.tf` against `versions.tofu`:
OpenTofu reads `versions.tofu` and ignores `versions.tf` of the same name, Terraform ignores `.tofu` files.
They differ in the minimum tool version, and `versions.tofu` carries an optional client-side state encryption block.
Delete the file of the tool the project does not use.

One module uses one tool: the tools download providers from different registries, so their lock files are not interchangeable.
After copying, generate and commit each layer's lock file for the CI platform and the maintainers' platforms:

```bash
tofu -chdir=cloud/access providers lock -platform=linux_amd64 -platform=darwin_arm64 -platform=darwin_amd64
tofu -chdir=cloud/workload providers lock -platform=linux_amd64 -platform=darwin_arm64 -platform=darwin_amd64
```

With Terraform, replace `tofu` by `terraform`, and set `IAC_BIN: terraform` in the workflow.
CI runs `init -lockfile=readonly`, so a missing or stale lock file fails the check job.

## Apply order

1. Create the GitHub environments `cloud-plan` and `cloud-apply`.
   Both need required reviewers; `cloud-apply` also prevents self-review and allows only the default branch.
   That deployment-branch rule is what keeps the apply identity out of reach of a PR:
   a `pull_request` run uses the PR branch's copy of the workflow, which can name any environment, and the cloud trusts the environment in the token.
2. Fill in the access layer's inputs and the `<…>` values in `backend.hcl` and `terraform.tfvars` ([below](#values-to-fill-in)).
3. Bootstrap the access layer as the administrator, through single sign-on:
   move `backend.tf` aside, then `init` and `apply` on local state.
   On Google Cloud the access layer turns on the IAM, IAM Credentials, Security Token Service, Resource Manager and Cloud Storage APIs that federation and the state bucket need.
   On Azure the state account accepts no account keys, so before the next step give yourself a data role on it, such as Storage Blob Data Contributor:
   Owner and Contributor manage the account but cannot read or write its blobs.
4. Put `backend.tf` back, then `init -migrate-state -backend-config=backend.hcl`, and delete the local state file.
5. Set the access layer's outputs as environment variables (the workflow's header lists them); none is a secret.
   Generate an age key pair for the saved plan (`age-keygen -o cloud-plan.agekey`):
   its public key goes in the `cloud-plan` variable `CLOUD_PLAN_AGE_RECIPIENT`, the key file's content in the `cloud-apply` secret `CLOUD_PLAN_AGE_KEY`; then delete the file.
6. Merge the workload layer and the workflow.
   From then on, a PR runs the plan in `cloud-plan`, and a merge to the default branch applies the plan of that run after approval in `cloud-apply`.

A later change to the access layer is applied by the administrator before the workflow change that relies on it.

### Values to fill in

| Value | Where | What to put |
|---|---|---|
| `<region>` | AWS `backend.hcl`, AWS and Google Cloud `terraform.tfvars` | the region of the state bucket, or of the workload |
| `<state bucket name>` | AWS and Google Cloud `backend.hcl` | the access layer's `state_bucket` output |
| `<state KMS key ARN>` | AWS `backend.hcl`, and `versions.tofu` when state encryption is on | the access layer's `state_kms_key_arn` output |
| `<state storage account name>` | Azure `backend.hcl` | the access layer's `state_storage_account` output |
| `<project ID>` | Google Cloud workload `terraform.tfvars` | the project the access layer was applied to (`gcp_project_id`) |
| `<projects/.../cryptoKeys/... key name>` | Google Cloud `versions.tofu`, when state encryption is on | the full Cloud KMS key name |

## The workflow

- `check` runs `fmt`, `init -backend=false` and `validate` on both layers, with no credentials and no environment.
- `plan` runs in `cloud-plan` with the plan identity and `-lock=false`.
  Its output is the review material.
  On the default branch it encrypts the saved plan to `CLOUD_PLAN_AGE_RECIPIENT` and keeps only the encrypted file as an artifact, for one day.
- `apply` runs only on the default branch, in `cloud-apply`, with the apply identity.
  It decrypts the saved plan of the same run and commit with the `CLOUD_PLAN_AGE_KEY` secret and applies exactly that plan, never a fresh one, so what the approver saw in the plan job is what is applied; a plan whose state has moved on is refused.
- `drift` runs weekly in `cloud-plan` with `plan -detailed-exitcode`.
  A drift fails the run with its own message, separate from a failed plan, and applies nothing.

The workflow runs on `pull_request`, never `pull_request_target`, and jobs from forks do not run.
Only the jobs that log in to the cloud get `id-token: write`.
In a public repository the plan log is readable by anyone with read access,
so mark sensitive values `sensitive`; the saved plan holds values in clear text, which is why it is uploaded only encrypted.
