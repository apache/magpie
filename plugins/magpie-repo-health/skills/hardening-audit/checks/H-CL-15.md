<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-15 · Keep audit logs in immutable storage

The audit logs should land in storage that the logged identities cannot change or delete, under a retention period they cannot shorten.

## Why it matters

**What it is.** The logs of H-CL-13 and H-CL-14 land in storage that nobody can change or delete before a retention period ends, and no CI identity can stop, narrow or redirect the logging.
On AWS the trail's bucket has versioning on and S3 Object Lock in compliance mode with a default retention.
On Google Cloud the Admin Activity and System Event logs are already kept, locked, in the `_Required` bucket, and the Data Access logs of H-CL-14 are routed to a log bucket with a locked retention.
On Azure the log storage account has version-level immutability under a locked default policy, or each log container has a locked time-based retention policy.
Either must allow protected append writes, since Azure Monitor writes its logs as append blobs.
One intact, locked copy of each kind of log is enough; other copies may stay changeable.
The AWS check is stricter: every trail that records management events must deliver to a locked bucket.

**What it protects.** The audit log itself, so that it still tells the truth after someone has broken in.

**If you skip it.** An attacker who gets in through CI can erase their tracks: delete the log files, stop the trail, or quietly narrow what it records.
On AWS, `cloudtrail:PutEventSelectors` can switch off read, data or KMS events without stopping the trail, so the trail still looks healthy.
You then learn of the break-in from its effects, with no record of how it happened or what else was touched.

**Before you turn it on.** Compliance-mode Object Lock is permanent for objects already written: nobody, not even the account's root user, can shorten their retention or delete them before it ends.
A retention set too long therefore cannot be undone for anything already logged, and is paid for in storage; one set too short can still be extended.
The bucket's default retention can still be lowered for new objects by whoever may change the bucket, which is why no CI identity may hold `s3:PutBucket*` on it.
A locked Google Cloud log bucket's retention cannot be changed at all, neither shortened nor extended; to keep logs longer, route them to a new locked bucket.
A locked Azure immutability policy cannot be shortened, only extended.
Choose the period with care.
The retention is the project's choice; keep the logs at least a year, because attacks are often found months after they began.
This measure protects the logs from CI identities, not from a maintainer's administrator session, or an attacker holding one, which can still stop or redirect the logging.
The step beyond it is a separate log-archive account, project or subscription that the project's own administrators cannot change.
The change is made in the cloud account by its administrator, from infrastructure code the guide drafts.

## How it is checked

- **External** Read the log destinations and the CI identities' permissions through the audit's cloud reads, which describe, list and get only.
  AWS: the Object Lock configuration and versioning of each trail's bucket, which must be in compliance mode with a default retention (governance mode does not count, since a permitted identity can bypass it).
  No CI identity may hold `s3:Delete*`, `s3:PutBucket*` or `s3:PutLifecycleConfiguration` on the bucket, or `cloudtrail:StopLogging`, `cloudtrail:DeleteTrail`, `cloudtrail:UpdateTrail` or `cloudtrail:PutEventSelectors` on the trail.
  The audit also reads the policy of each trail's log bucket, not of any publishing bucket: a statement that allows a CI identity `s3:DeleteObject`, `s3:PutBucketPolicy` or `s3:PutLifecycleConfiguration` is a GAP, a bucket with no policy adds no extra grant, and a policy the audit cannot read or parse is UNKNOWN.
  Google Cloud: the project's sinks and log buckets, for a sink that routes every Data Access log to a bucket with a locked retention.
  No CI identity may hold `logging.sinks.*`, `logging.buckets.*` or `logging.exclusions.*` write permissions, or `resourcemanager.projects.setIamPolicy`, which can switch the Data Access logs off.
  Azure: the immutability of each log store, version-level on the account under a locked default policy or a locked time-based policy on each log container, either with protected append writes allowed.
  No CI identity may change the diagnostic settings, the immutability policy, the storage account or role assignments.

That no CI identity can change the logging counts only for the identities the audit looked at.
When it finds no CI identity, or does not find one that `identities` or `iam_users` in `repo-health-config.md` names, the measure is UNKNOWN: CI may sign in with a long-lived credential instead.
It is also UNKNOWN when CI signs in with the access key of an AWS IAM user, whose policies the audit cannot read, or holds a role whose permissions the audit does not know, such as a custom role or a Google Cloud role outside the audit's list.

The audit reads only the log stores the vetted-ops cloud policy lists: on AWS the trail's bucket under `buckets` in the `[cloud.aws]` section, on Azure the log storage account under `storage_accounts` in the `[cloud.azure]` section.
A log store the policy does not list is UNKNOWN.

The retention must be set and locked; its length is advice, not checked.
A CI permission inside the selected account, project or subscription that can disable, narrow or redirect the logging is always a GAP, even when the log store belongs to someone else.
A project whose CI reaches no cloud account has nothing to check.

**Logging run by someone else.** Where the log store sits in another account, project or subscription, the check reports UNKNOWN naming the owner, never GAP.
That covers an AWS Organizations trail, a Google Cloud sink to another project or a folder or organization sink the project cannot see, an Azure storage account in another subscription, and an Azure management-group diagnostic setting that may keep a locked copy of the activity log.
One exception on AWS: a trail of the project's own account whose bucket is in another account is UNKNOWN with no owner named, since the reads cannot see who owns a bucket.
Confirm the protection with that owner and record the confirmation as [H-CL-13 describes](H-CL-13.md#how-it-is-checked).

**Pitfall** Azure creates a log container only when the first logs arrive, so a check of a container's policy finds nothing before then; version-level immutability on the account does not depend on the containers.

## Change routes

- **All profiles** Draft infrastructure code for the protected log storage and remove the log-disabling permissions from the CI identities.
