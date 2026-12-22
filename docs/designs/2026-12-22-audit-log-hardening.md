<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Audit logging: a complete, tamper-proof record of access and sensitive operations](#audit-logging-a-complete-tamper-proof-record-of-access-and-sensitive-operations)
  - [Intent](#intent)
  - [Goals](#goals)
  - [Non-goals](#non-goals)
  - [Anti-goals (a failure even if it works)](#anti-goals-a-failure-even-if-it-works)
  - [Constraints](#constraints)
  - [Approaches](#approaches)
  - [Design](#design)
    - [The measures](#the-measures)
    - [Routes](#routes)
    - [Checking](#checking)
    - [Recording an owner's confirmation](#recording-an-owners-confirmation)
    - [Teaching content](#teaching-content)
  - [Decided](#decided)
  - [Calls made in this design (to check)](#calls-made-in-this-design-to-check)
  - [Left to the builder](#left-to-the-builder)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Audit logging: a complete, tamper-proof record of access and sensitive operations

**Status:** proposed

## Intent

After a compromise, maintainers need to answer who did what, when, and with which credential.
The hardening catalogue covers *who may act* in a project's cloud accounts (federation, pinned trust, least privilege, short lifetimes) but nothing makes sure the actions are *recorded*.
It also has no measure that keeps a record out of reach of the people and identities it records, so an attacker who gets in can erase their tracks.
H-SC-07 asks maintainers to "review the audit log" during a credential rotation, and assumes one exists.

This design adds measures for audit logging of all access and sensitive operations, at the cloud providers a project uses and on GitHub, and makes those logs immutable for a retention period.

## Goals

- Every cloud account, project or subscription that CI or the maintainers use records administrative, write and identity operations, in every region.
- Reads of sensitive data (secrets, keys, and storage that receives published content) are recorded as well.
- The logs land in storage that the identities they record cannot change, delete or shorten the retention of.
- The GitHub organization audit log, including Git events and token and secret access, is kept beyond GitHub's default retention in storage that cannot be edited.
- Each measure explains, in the existing "Why it matters" format, what it protects, what goes wrong without it and what turning it on costs.

## Non-goals

- Reviewing or alerting on the logs: this design makes the record exist and survive; acting on it stays with H-SC-07 and the project's own monitoring.
- An organization- or enterprise-level audit mode: the audit stays per repository (approach A below).
- Self-hosted runner hosts and other machines outside the three cloud providers and GitHub.
- Protecting the logs from the maintainers' own administrator identities (a separate log-archive account): named as the next step, not checked.

## Anti-goals (a failure even if it works)

- A measure that a repository maintainer cannot act on and that the audit nags about as a GAP.
  Settings only an organization or enterprise owner can change are confirmed with that owner, never reported as the maintainer's gap.
- A new cloud read that can write, list credentials' secret values or reach outside the policy's scope.
- Turning on data-access logging without saying what it costs: it is billed per event, and on a busy bucket the bill can be larger than the bucket's.
- ASF wording outside the `asf` route or `asf-only` markers.

## Constraints

- The audit runs per repository, often with a maintainer's token; it cannot read organization audit-log or streaming settings.
- The GitHub organization audit log is readable by organization owners only; streaming it needs GitHub Enterprise Cloud; under the `asf` profile the organization belongs to ASF Infra.
- Cloud checks run through `vetted-op-cloud`: a closed catalogue of describe, list and get calls, validated parameters, scope from the policy, single sign-on only.
- A cloud measure finds nothing to check in a project without a cloud account, so it keeps its level (the levels guide's rule).
- Catalogue rules: stable IDs, `check_kind`, routes per profile, no ASF wording outside `routes.asf`; check pages with a "Why it matters" section in the four-part format the validator checks.

## Approaches

- **A. Repository maintainers (chosen).**
  Cloud audit logging becomes measures checked through new cloud reads wherever the project owns the account.
  The GitHub measures are confirmed with whoever owns the organization: their route names the owner (Infra under `asf`), and the audit reports them as UNKNOWN until a confirmation is recorded.
  This fits the audit's per-repository model; the GitHub half is confirmed by a person, not read by the tool.
- **B. Also organization and enterprise owners.**
  An organization-level mode that reads audit-log and streaming settings with an owner token.
  Stronger, but a new scope and new vetted reads that most adopters can never run.

The user chose A.

## Design

### The measures

IDs continue each category.
Priorities follow [the levels guide](../repo-health/hardening-levels.md).

| ID | Measure | Priority | `check_kind` |
|---|---|---|---|
| H-CL-13 | Every account, project or subscription that CI or the maintainers use records administrative, write and identity operations in all regions | 3 standard | E |
| H-CL-14 | Reads of sensitive data are recorded: secrets, keys, and storage that receives published content | 4 advanced | E |
| H-CL-15 | The audit logs land in storage that the logged identities cannot change or delete, under a retention period they cannot shorten | 3 standard | E |
| H-MN-06 | The organization audit log is kept beyond GitHub's default retention by streaming it to storage that cannot be edited | 4 advanced | E |
| H-MN-07 | The audit log stream includes Git events and token and secret access events, with source IP addresses where GitHub offers them | 5 exemplary | E |

What each measure means per provider:

- **H-CL-13.**
  AWS: a multi-region CloudTrail trail that logs management events, read and write, with log file validation on and KMS events not excluded
  (Secrets Manager `GetSecretValue` and KMS cryptographic calls are management read events, so this measure owns their capture).
  Google Cloud: Admin Activity and System Event audit logs are always on and kept for 400 days, locked, in the `_Required` bucket, which satisfies this measure and H-CL-15 for them; the check confirms no exclusion drops them.
  Azure: a diagnostic setting on the subscription's activity log that sends every category to the storage of H-CL-15.
- **H-CL-14.**
  Reads and writes of secrets and keys, and writes to storage that receives published content, are recorded.
  Reads of publishing storage are not required: it usually serves public downloads, logging them costs much and shows little, and Google Cloud writes no Data Access logs for access through `allUsers` or `allAuthenticatedUsers` anyway.
  AWS: CloudTrail data events, write-only, for the publishing buckets (secret and key reads are H-CL-13's).
  Google Cloud: Data Access audit logs, `DATA_READ` and `DATA_WRITE` for Secret Manager and Cloud KMS, `DATA_WRITE` for Cloud Storage, read from the effective audit configuration (see Checking), routed to a locked log bucket, since `_Default` keeps them 30 days with editable retention.
  Azure: resource logs (`AuditEvent`) for each Key Vault, and storage write logs for the publishing storage accounts.
- **H-CL-15.**
  AWS: the trail's bucket has S3 Object Lock in compliance mode with a default retention, and versioning on.
  No CI identity holds `s3:Delete*`, `s3:PutBucket*` (which covers lowering the default retention for new objects) or `cloudtrail:StopLogging`, `DeleteTrail`, `UpdateTrail` or `PutEventSelectors` (which can switch off read, data or KMS events without stopping the trail).
  Google Cloud: the log bucket for H-CL-14's logs has a locked retention period; no CI identity holds `logging.sinks.*`, `logging.buckets.*` or `logging.exclusions.*` write permissions, or `resourcemanager.projects.setIamPolicy` (which can switch off Data Access logs).
  Azure: storage with version-level immutability on the account (containers appear only once logs arrive, so a per-container check finds nothing before then), or a locked time-based policy on the container with protected append writes allowed, since Azure Monitor writes append blobs; no CI identity can change diagnostic settings or the policy.
  The retention period is the project's choice; the page suggests at least a year, and says why (attacks are often found months later).
- **H-MN-06.**
  The organization audit log is streamed to a store that H-CL-15's rules make immutable.
  Streaming is configured by enterprise owners and needs GitHub Enterprise Cloud; without it there is no audit-log API to export from on a schedule, only a manual export in the web interface, which the page names as the fallback.
  A repository owned by a user account, or an organization without Enterprise Cloud, finds nothing to check: the measure keeps its level and the audit reports it as not applicable, with that reason.
- **H-MN-07.**
  The stream includes Git events (clone, fetch, push, which exist only in the stream and the Enterprise Cloud API, kept seven days), API request events where the enterprise has them, the token and secret lifecycle events GitHub records, and source IP addresses where the enterprise turns IP disclosure on.
  GitHub does not record a workflow reading an Actions secret; the teaching text must not promise that it does.
  Not applicable without Enterprise Cloud, as H-MN-06.

H-SC-07's runbook step "review the audit log" links to H-CL-13 and H-MN-06.

### Routes

- Cloud measures: `Infrastructure code` on every profile, as the other `CL` measures, with Terraform or OpenTofu recipes in `hardening-apply` (in line with H-CL-09).
- GitHub measures:
  `asf`: "Ask ASF Infra", naming what to ask for;
  `self-admin`: "Enterprise settings (enterprise owner)";
  `delegated`: "Ask the enterprise owner".

### Checking

- **Cloud.**
  New read operations in `vetted-op-cloud`, describe, list and get only, under the existing rules (validated parameters, scope from the policy, no credential values).
  Likely: `cloudtrail describe-trails`, `get-trail-status`, `get-event-selectors`; `s3api get-object-lock-configuration`, `get-bucket-versioning`; `gcloud logging sinks list`, `logging buckets describe`, the project's `auditConfigs` from `get-iam-policy`; `az monitor diagnostic-settings list`, `az storage container immutability-policy show`.
  The cloud checker in `repo-hardening` turns their output into PASS or GAP per measure, and UNKNOWN where a read is not configured.
  On Google Cloud the audit configuration is read as it takes effect, including what the folder and organization set, since inherited `auditConfigs` do not appear in the project's own policy.
- **Logging run by someone else.**
  Where the logging is managed centrally (an AWS Organizations trail, a Google Cloud organization or folder sink, Azure logging run by a platform team or ASF Infra), the checker sees evidence it cannot follow, such as a trail whose bucket is in another account.
  It then reports UNKNOWN with the owner named, never GAP, and the finding may be confirmed (next section).
- **GitHub.**
  The audit cannot read these settings, so the two measures are UNKNOWN with the owner named, until the maintainers record a confirmation (next section).

### Recording an owner's confirmation

A new optional `confirm` map in the `repo_health.hardening` block of `repo-health-config.md`, next to `opt_out` and in the same shape: keyed by measure ID, with who confirmed it (a role or handle, never a credential), the date, and an `until` after which it must be confirmed again (default one year).
The audit reports a confirmed measure as PASS, marked "confirmed", and lists expired confirmations as UNKNOWN again.
A confirmation counts only from the committed, reviewed layer: one in the personal layer is ignored and reported as such, since it would turn a row into PASS on one person's unreviewed word.
A new catalogue field, `confirmable = true`, names the measures that may be confirmed (the GitHub ones, and the cloud ones for the centrally managed case); the validator refuses a confirmation of any other measure, so it can never stand in for a check the tool can make.

### Teaching content

- A check page for each new measure, with the four-part "Why it matters" section.
  "Before you turn it on" states the costs: data events and Data Access logs are billed per event;
  Object Lock in compliance mode cannot be shortened for a written object version even by the account's root, so a wrong retention is permanent for everything already logged, while the bucket's default can still be lowered for new objects by whoever may change the bucket.
  Real incidents only where they fit and can be cited; none is invented.
- The `CL` and `MN` category pages of the guide's `learn/` gain a short paragraph on audit logs.
- Glossary entries for the new terms (for example `audit-log`, `object-lock`, `log-retention-lock`), with the slugs added to `## Asked in step 1` only if they belong there.

## Decided

- Approach A: repository maintainers; GitHub measures confirmed with the owner.
- "All access" includes reads of sensitive data (secrets and keys), not only administrative and write operations.
- Reads of publishing storage are not logged; writes to it are.
- The logs are protected from the CI identities, not from the maintainers' own administrator identities:
  no separate log-archive account, project or subscription is required.
  Each H-CL-15 page says plainly that the measure does not stop a maintainer's administrator session, or an attacker holding one, from stopping or redirecting the logs, and names a separate log-archive account as the step beyond it.
- Measures and priorities as in the table.

## Calls made in this design (to check)

- The `confirm` map: committed layer only, a one-year default, a confirmed measure counts as PASS, and `confirmable` in the catalogue.
- Centrally managed logging reported as UNKNOWN with the owner named, and confirmable.
- The suggested retention of at least a year, offered as advice, not checked.
- Google Cloud's `_Required` bucket counts for Admin Activity and System Event logs.
- The GitHub measures are not applicable without Enterprise Cloud or for a user-owned repository, rather than UNKNOWN for ever.

## Left to the builder

- The exact read operations and their parameter patterns.
- The Terraform recipes for the cloud measures.
- The incident examples, each checked before use.
- Eval cases for the audit's handling of confirmations and of the new measures.
