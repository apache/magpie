<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-14 · Record reads and writes of sensitive data

Reads and writes of secrets and keys, and writes to storage that receives published content, should be recorded.

## Why it matters

**What it is.** The cloud provider records every read and write of a secret or key, and every write to the storage your releases or website are published from.
Reads of the publishing storage are not required: it usually serves public downloads, so logging them costs much and shows little, and Google Cloud writes no Data Access logs for access through `allUsers` or `allAuthenticatedUsers` anyway.
On AWS, reads of Secrets Manager secrets and KMS cryptographic calls are management events that H-CL-13's trail already records, so this measure adds CloudTrail data events, write-only, for the publishing buckets.
On Google Cloud, Data Access audit logs are off by default for every service but BigQuery: this measure turns on reads and writes for Secret Manager and Cloud KMS and writes for Cloud Storage, and routes them to a locked log bucket, because the `_Default` bucket they otherwise land in keeps them for 30 days under a retention anyone with the right role can change.
On Azure it is the `AuditEvent` resource log of each Key Vault, and the `StorageWrite` log of each storage account that receives published content.

**What it protects.** The secrets and keys CI uses, and the files your users download.

**If you skip it.** Administrative logging shows that an identity had access to a secret or a bucket, not what it did with it.
Without this record you cannot tell which secrets a stolen credential read, so you cannot limit the rotation to them, and you cannot tell which published files were replaced or when.

**Before you turn it on.** Data events and Data Access logs are billed per event, and on a busy bucket the logging bill can be larger than the bucket's own.
Scope the logging to the sensitive resources, the secret and key services and the publishing storage, rather than turning it on for every service and bucket in the account.
Writes to publishing storage are usually rare, which keeps their logging cheap.
The change is made in the cloud account by its administrator, from infrastructure code the guide drafts.

## How it is checked

- **External** Read the logging configuration through the audit's cloud reads, which describe, list and get only.
  AWS: secret and key reads and writes follow H-CL-13's management-event coverage, and the data-event selectors of a logging, multi-region trail must record writes to each publishing bucket.
  Google Cloud: the audit configuration as it takes effect, including what the folders and the organization set, since inherited settings do not appear in the project's own policy; a setting for `allServices` counts, a CI identity listed among the exempted members fails the measure, and the logs must reach a sink.
  Azure: the diagnostic settings of each Key Vault, once the vaults can be named, and of the blob service of each publishing storage account, where the `audit` or `allLogs` category group also counts.

The publishing storage is the storage H-CL-06 protects; with none, the publishing part is UNKNOWN.
The audit's Azure reads do not list a subscription's Key Vaults, and the vaults CI uses cannot yet be named in the project configuration, so on Azure the secret and key part is UNKNOWN for now.
A project whose CI reaches no cloud account has nothing to check.

Where the logging is run from another account, such as an AWS Organizations trail seen from a member account, the check reports UNKNOWN naming the owner, never GAP.
Confirm the logging with that owner and record the confirmation as [H-CL-13 describes](H-CL-13.md#how-it-is-checked).

**Pitfall** Turning on Data Access logs on Google Cloud without a sink to a locked bucket keeps them for only 30 days, and someone with the right role can shorten even that.

## Change routes

- **All profiles** Draft infrastructure code that turns the logging on for the sensitive resources only.
