<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-MN-06 · Keep the organization audit log beyond the default retention

The organization audit log should be streamed to storage that cannot be edited, so it outlives GitHub's default retention.

## Why it matters

**What it is.** GitHub streams the organization's audit log, as events happen, to storage outside GitHub that nobody can edit, such as a bucket protected as H-CL-15 describes.

**What it protects.** The record of who changed the organization's and the repositories' settings, rules, members and secrets, and when.

**If you skip it.** GitHub keeps the audit log for a limited time only, and a break-in is often found months after it began, when the events that show how it started may be gone.
The log also stays readable inside GitHub by the organization's owners, beside the accounts an attacker may already hold.

**Before you turn it on.** Streaming is set by enterprise owners and needs GitHub Enterprise Cloud, so a repository maintainer usually asks for it rather than turning it on.
Without Enterprise Cloud there is no audit-log API to export from on a schedule; the only fallback is a manual export from the organization's audit log page in the web interface, repeated before older events age out.
The receiving storage has a cost that grows with the retention, and its immutability follows the same rules and trade-offs as H-CL-15.
<!-- asf-only -->
Under the ASF profile the organization belongs to ASF Infra, so the request goes to INFRA, on a ticket the guide drafts.
<!-- /asf-only -->

## How it is checked

- **External** The audit runs per repository and cannot read the organization's audit log or its streaming settings, so the measure is UNKNOWN, naming the owner to ask, until a confirmation is recorded.
  Ask the enterprise owner whether the audit log is streamed and where to, and whether that storage is immutable.

Record their answer in the `confirm` map of the `repo_health.hardening` block in the committed `repo-health-config.md`:

```yaml
repo_health:
  hardening:
    confirm:
      H-MN-06:
        by: "enterprise owner"   # a role or handle, never a credential
        date: 2026-12-22
        until: 2027-12-22        # optional; one year after date by default
```

The audit then reports the measure as PASS, marked as confirmed, until the `until` date, after which it is UNKNOWN again.
A confirmation counts only from the committed, reviewed configuration: one in the personal layer is ignored and reported.

There is nothing to check, and the audit says why, when the committed configuration records `github_enterprise: false` (streaming needs Enterprise Cloud) or `owner_type: user` (a repository owned by a user account has no organization audit log).

**Pitfall** A stream that reaches storage anyone in the receiving account can delete from keeps the events longer, but not safe from an attacker who also holds that account.

## Change routes

- `self-admin` Point the enterprise owner at the audit log streaming settings of the enterprise.
- `delegated` Draft a request to the enterprise owner to stream the audit log to immutable storage, and to confirm it.
- `asf` Draft a request to ASF Infra asking whether the organization's audit log is streamed to immutable storage, and to confirm it.
