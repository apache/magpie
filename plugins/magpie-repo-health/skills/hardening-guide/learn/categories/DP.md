<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Dependencies

Everything your build installs runs with your build's access, and much of it ships to your users.
These measures keep dependency versions fixed and reviewed, and move to new versions on purpose rather than by accident.

## The attacks

- **A malicious new release of a dependency.** In 2025 the Shai-Hulud worm published infected versions of many npm packages using their maintainers' stolen tokens
  ([GitHub](https://github.blog/security/supply-chain-security/our-plan-for-a-more-secure-npm-supply-chain/)),
  and the malicious Nx versions stole credentials from the machines that installed them
  ([GitHub advisory](https://github.com/advisories/GHSA-cxm3-wv7p-598c)).
  A build without a lock file installs whatever is newest at that moment.
- **A known vulnerability nobody noticed.** A dependency with a published fix stays in the project until someone is told about it.

## The measures

- Lock files committed and CI tools pinned:
  [H-DP-02](../../../hardening-audit/checks/H-DP-02.md).
- Alerts for known vulnerabilities, and a review of new dependencies in pull requests:
  [H-DP-04](../../../hardening-audit/checks/H-DP-04.md), [H-DP-03](../../../hardening-audit/checks/H-DP-03.md).
- Grouped update pull requests with a cooldown, so a malicious release is often pulled before your bot proposes it:
  [H-DP-01](../../../hardening-audit/checks/H-DP-01.md).

## Before you start

Update pull requests are work: grouping them per ecosystem keeps the number manageable.
A cooldown of a few days delays version updates, not security updates.
Committing a lock file for a library changes nothing for its users, who resolve their own versions; it fixes what your CI tests against.
