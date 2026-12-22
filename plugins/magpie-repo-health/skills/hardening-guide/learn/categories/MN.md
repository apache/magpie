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

## The measures

- Secret scanning and push protection:
  [H-MN-01](../../../hardening-audit/checks/H-MN-01.md).
- Code scanning on pull requests and the default branch:
  [H-MN-02](../../../hardening-audit/checks/H-MN-02.md).
- Notifications for publish jobs, settings read back after each change, and a periodic Scorecard run:
  [H-MN-03](../../../hardening-audit/checks/H-MN-03.md), [H-MN-04](../../../hardening-audit/checks/H-MN-04.md), [H-MN-05](../../../hardening-audit/checks/H-MN-05.md).

## Before you start

Push protection occasionally stops a test fixture that only looks like a secret; the person pushing can mark it and continue.
Code scanning adds findings to triage; start with the default rules and tune from there.
