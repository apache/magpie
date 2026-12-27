<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Single sign-on access for the cloud CLIs](#single-sign-on-access-for-the-cloud-clis)
  - [The dedicated configuration folders](#the-dedicated-configuration-folders)
  - [Checked before every call](#checked-before-every-call)
  - [AWS: IAM Identity Center](#aws-iam-identity-center)
  - [Google Cloud: your login, through impersonation](#google-cloud-your-login-through-impersonation)
  - [Azure: Entra ID](#azure-entra-id)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Single sign-on access for the cloud CLIs

The cloud checks of the repo-health family read AWS, Google Cloud and Azure settings through `vetted-op-cloud`, never through a direct `aws`, `gcloud` or `az` call.
This page is the login guide for each provider: the one-time setup an administrator does, the login a maintainer runs in their own terminal, and what the dispatcher refuses.
The `hardening-audit` skill's [guided setup](../../plugins/magpie-repo-health/skills/hardening-audit/cloud-setup.md#guided-setup) hands you the steps of this page when a project first names a cloud provider.
The dispatcher itself is described in [Cloud reads through `vetted-op-cloud`](../../tools/vetted-ops/README.md#cloud-reads-through-vetted-op-cloud).

## The dedicated configuration folders

Each provider has its own configuration folder under `~/.config/apache-magpie/cloud/`, separate from your everyday `~/.aws`, `~/.config/gcloud` and `~/.azure`:

| Provider | Folder | Variable the dispatcher sets |
|---|---|---|
| AWS | `~/.config/apache-magpie/cloud/aws/` | `AWS_CONFIG_FILE=…/aws/config`, `AWS_SHARED_CREDENTIALS_FILE=…/aws/credentials` |
| Google Cloud | `~/.config/apache-magpie/cloud/gcloud/` | `CLOUDSDK_CONFIG=…/gcloud` |
| Azure | `~/.config/apache-magpie/cloud/azure/` | `AZURE_CONFIG_DIR=…/azure` |

The dispatcher resolves `~` from the account database, not from `$HOME`, and gives the CLI no other configuration location.
Create the folders once, readable only by you:

```bash
mkdir -p ~/.config/apache-magpie/cloud/{aws,gcloud,azure}
chmod 700 ~/.config/apache-magpie/cloud ~/.config/apache-magpie/cloud/*
```

Every login below runs in **your own terminal**, with the folder's variable set on the command line.
The agent never runs a login: the login commands are not in the dispatcher's catalogue, and the secure setup keeps the agent out of these folders.

## Checked before every call

Before the first call of each run, the dispatcher confirms that the active login comes from single sign-on or impersonation.
When it does not, it refuses the call and prints the login command for that provider.
The checks read the provider's own answers through fixed CLI reads and the file metadata of the dedicated folder; they never read, print or log a credential value.

| Provider | The check | Refused |
|---|---|---|
| AWS | `aws configure list` shows the profile's credentials as `sso`; `aws sts get-caller-identity` names the policy's account through an `AWSReservedSSO_…` role; `aws/credentials` is absent or empty | a profile with an access key (`shared-credentials-file`, `config-file`, `env`), a role chained from another profile, a credential process, an IAM user, an expired session |
| Google Cloud | `gcloud auth list` shows an active account and no service account; `gcloud config list` sets neither `auth/credential_file_override` nor `auth/access_token_file` | `gcloud auth activate-service-account --key-file`, a key file or token file set as a property, no active login |
| Azure | `az account show` names an account of type `user` in the policy's tenant; no `service_principal_entries` file in `azure/` | `az login --service-principal` with a client secret or certificate, a managed identity |

When a session expires during a run, the provider CLI's error is shown (redacted) together with the login command.
The cloud measures of that run are UNKNOWN; there is no stored fallback.

## AWS: IAM Identity Center

**Administrator, once.**
In IAM Identity Center, create a permission set holding the read calls of the audit (or the AWS managed `SecurityAudit` and `ViewOnlyAccess` policies), with a session duration of one hour.
Assign it to the maintainers who run the audit, for each account the policy lists.

**Maintainer, once.**
Create a single sign-on profile in the dedicated folder.
The profile name is the one the policy maps the account to in `[cloud.aws.accounts]`:

```bash
AWS_CONFIG_FILE=~/.config/apache-magpie/cloud/aws/config \
  aws configure sso --profile magpie-audit
```

`aws configure sso` asks for the start URL and region of your IAM Identity Center, then lets you pick the account and the permission set.
It writes only the profile; no key is stored.

**Maintainer, each session.**

```bash
AWS_CONFIG_FILE=~/.config/apache-magpie/cloud/aws/config \
  aws sso login --profile magpie-audit
```

Log out with the same variable and `aws sso logout`.
The AWS CLI keeps the single sign-on token cache under `~/.aws/sso/cache/`, whatever `AWS_CONFIG_FILE` says; the secure setup keeps the agent out of `~/.aws` as well.

**Refused.**
Never run `aws configure` (without `sso`) in the dedicated folder: it writes an access key to `aws/credentials`, and the dispatcher refuses every call while that file holds anything.

For your own everyday access to the account and for read-only AWS access in agent sessions outside these checks, see [AWS account access through IAM Identity Center](../setup/aws-identity-center-access.md).

## Google Cloud: your login, through impersonation

**Administrator, once.**
Create a service account in each project the policy lists, holding a custom role with the audit's read permissions, including `orgpolicy.policy.get` on the organization, which the credential-lifetime read needs.
Grant the maintainers `roles/iam.serviceAccountTokenCreator` on that service account, and no project role of their own beyond what they already hold.
The policy names it in `[cloud.gcp] impersonate`; every call of the catalogue passes `--impersonate-service-account`, and the tokens it gets last one hour.

**Maintainer, each session.**
Log in with your own account, through your organisation's identity provider (Cloud Identity, or workforce identity federation with `--login-config`):

```bash
CLOUDSDK_CONFIG=~/.config/apache-magpie/cloud/gcloud \
  gcloud auth login
```

Log out with the same variable and `gcloud auth revoke`.

**Refused.**
Never run `gcloud auth activate-service-account --key-file` in the dedicated folder, and do not set `auth/credential_file_override` or `auth/access_token_file` there.
A service account in `gcloud auth list` means its key was used to log in; revoke it with `gcloud auth revoke <account>` and the same `CLOUDSDK_CONFIG`.

## Azure: Entra ID

**Administrator, once.**
Give the maintainers `Reader` on each subscription the policy lists, plus the directory read permission the application credential reads need (for example the `Directory Readers` role).
Optionally make these assignments eligible through Privileged Identity Management, so a maintainer activates them just in time.

**Maintainer, each session.**
Log in through Entra ID, in the browser or with a device code, to the tenant the policy names:

```bash
AZURE_CONFIG_DIR=~/.config/apache-magpie/cloud/azure \
  az login --tenant <tenant-id>
```

Add `--use-device-code` when no browser is at hand.
Log out with the same variable and `az logout`.

**Refused.**
Never run `az login --service-principal` (with a client secret or a certificate file) or `az login --identity` in the dedicated folder.
The dispatcher refuses any account whose type is not `user`, and any stored service principal entry in `azure/`.
