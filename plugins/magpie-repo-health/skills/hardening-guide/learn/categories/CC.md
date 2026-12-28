<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Contact channel

Someone who finds a vulnerability in your project needs a private way to tell you.
These measures publish that way and make sure it works.

## The failure

- **No private address.** A finder with nowhere private to go opens a public issue, and the vulnerability is public before there is a fix.
- **An address nobody reads.** A report that sits unanswered is often published by the finder after a waiting period, again before a fix.

## The measures

- `SECURITY.md` names the private address and how fast you answer:
  [H-CC-01](../../../hardening-audit/checks/H-CC-01.md).
- GitHub's private vulnerability reporting, so a finder can report from the repository page:
  [H-CC-02](../../../hardening-audit/checks/H-CC-02.md).

## Before you start

Only promise response times the team can keep, and check that the address reaches more than one person.
Private reporting creates draft advisories; someone has to watch for them.

<!-- asf-only -->
Under the ASF profile, reports go to the project's private security list and the ASF security team, and `SECURITY.md` points there.
A project that wants GitHub's private reporting as well agrees it with security@apache.org first, so that measure sits at a lower priority
(see [Hardening levels](../../../../../../docs/repo-health/hardening-levels.md#private-vulnerability-reports-asf)).
<!-- /asf-only -->
