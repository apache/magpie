<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Monitoring

The other measures prevent; these ones notice.
They find a leaked secret or a vulnerable pattern before an attacker does, and tell you when something changes or fails.

## The failures

- **A committed secret.** Automated scanners watch public repositories, so a token pushed by mistake can be found and used before anyone notices it.
  Push protection refuses the push; secret scanning finds the ones already there.
- **A known-bad pattern in new code.** Static analysis catches injection and similar bugs in the pull request, before they ship.
- **A setting that changed without anyone noticing.** Settings drift after a manual change or a failed update; reading them back is the only way to know they hold.
- **A failed publish nobody saw.** A release job that fails, or succeeds when no release was planned, should reach a person.
- **A break-in found too late.** GitHub keeps the organization audit log for a limited time, and Git events for seven days only, so a leak found months later may have no record left of how it began.

## Audit logs

The organization audit log records who changed settings, rules, members and secrets; the audit log stream can also carry Git events and the source address of each event.
Streaming it to storage nobody can edit keeps that record past GitHub's retention and out of an attacker's reach.
Streaming is set by enterprise owners and needs GitHub Enterprise Cloud; without it the only fallback is a manual export from the web interface.
The audit cannot read these settings, so it asks you to confirm them with the enterprise owner and to record the confirmation.
GitHub does not record a workflow reading an Actions secret, so the log shows when a secret changed, not which run used it.
<!-- asf-only -->
Under the ASF profile the organization belongs to ASF Infra, so these questions go to INFRA.
<!-- /asf-only -->

## The measures

- Secret scanning and push protection:
  [H-MN-01](../../../hardening-audit/checks/H-MN-01.md).
- Code scanning on pull requests and the default branch:
  [H-MN-02](../../../hardening-audit/checks/H-MN-02.md).
- Notifications for publish jobs, settings read back after each change, and a periodic Scorecard run:
  [H-MN-03](../../../hardening-audit/checks/H-MN-03.md), [H-MN-04](../../../hardening-audit/checks/H-MN-04.md), [H-MN-05](../../../hardening-audit/checks/H-MN-05.md).
- The organization audit log streamed to storage nobody can edit, with Git events and source addresses:
  [H-MN-06](../../../hardening-audit/checks/H-MN-06.md), [H-MN-07](../../../hardening-audit/checks/H-MN-07.md).

## Before you start

Push protection occasionally stops a test fixture that only looks like a secret; the person pushing can mark it and continue.
Code scanning adds findings to triage; start with the default rules and tune from there.
