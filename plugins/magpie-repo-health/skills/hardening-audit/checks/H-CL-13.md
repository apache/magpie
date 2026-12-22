<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-13 · Record administrative operations in every region

Every cloud account, project or subscription that CI or the maintainers use should record administrative, write and identity operations in all regions.

## Why it matters

**What it is.** The cloud provider writes an audit log entry for every administrative, write and identity operation in the account, in every region: who called what, when, from where and with which credential.
On AWS this is a multi-region CloudTrail trail that records read and write management events, with log file validation on and KMS events not excluded.
On Google Cloud the Admin Activity and System Event audit logs are always on and kept, locked, for 400 days in the `_Required` bucket, and Google Cloud lets no one turn them off or exclude them.
On Azure it is a diagnostic setting on the subscription's own activity log that sends every category to storage.

**What it protects.** Your ability to answer, after a leak or a break-in, who did what in the account, when, and with which credential.

**If you skip it.** An attacker with a stolen CI credential can create identities, change permissions or read secrets, and at most the provider's short built-in history records it.
On AWS and Azure that history holds about 90 days of management events, which no one can lock and which an investigation that starts later misses.
A trail limited to one region misses whatever the attacker does in the others, and the rotation runbook of H-SC-07 asks you to review a log that does not exist.

**Before you turn it on.** Storing the logs has a cost, and a provider may charge for a second copy of them; the per-event charges that can grow large come with H-CL-14's data-access logs, not with this measure.
Where the logs land, and who can delete them, is H-CL-15's subject.
The change is made in the cloud account by its administrator, from infrastructure code the guide drafts.
If your organization already runs the logging centrally, for example through an organization trail or sink, there is nothing to add: confirm it with whoever runs it.

## How it is checked

- **External** Read the logging configuration through the audit's cloud reads, which describe, list and get only.
  AWS: the CloudTrail trails visible in the account, their status and event selectors.
  A logging, multi-region trail with global service events must record every management event, read and write, with KMS events not excluded, and have log file validation on.
  Google Cloud: the log sinks, log buckets and exclusions of the project, and the audit configuration of the project, its folders and its organization; the check reads the sinks and exclusions to confirm that the Admin Activity and System Event logs reach the `_Required` bucket.
  Azure: the subscription's diagnostic settings, which must send every activity log category to a storage account.

The result is PASS or GAP where the reads settle it, and UNKNOWN where a read is not configured or fails.
A project whose CI reaches no cloud account has nothing to check.

**Logging run by someone else.** Where the logging is run from another account, such as an AWS Organizations trail seen from a member account, the check cannot follow it and reports UNKNOWN naming the owner, never GAP.
On Azure the subscription needs its own diagnostic setting for this measure, even when a management group also exports its activity log.
Ask that owner to confirm the logging meets this measure, then record their confirmation in the `confirm` map of the `repo_health.hardening` block in the committed `repo-health-config.md`:

```yaml
repo_health:
  hardening:
    confirm:
      H-CL-13:
        by: "cloud platform team"   # a role or handle, never a credential
        date: 2026-12-22
        until: 2027-12-22           # optional; one year after date by default
```

A confirmation turns only an UNKNOWN row into PASS, marked as confirmed.
It counts only from the committed, reviewed configuration: one in the personal layer is ignored and reported, and one past its `until` makes the row UNKNOWN again.

**Pitfall** A trail that exists but has stopped logging, or records only write events, looks fine in a console list; the check reads the trail's status and event selectors, not just its presence.

## Change routes

- **All profiles** Draft infrastructure code that turns the logging on, or a request to the owner of central logging to confirm it.
