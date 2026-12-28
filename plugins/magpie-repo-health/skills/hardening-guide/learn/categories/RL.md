<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Releases and publishing

Publishing is the moment your code reaches users, so it is where an attacker gets the most for the least.
These measures make sure a release can only come from a reviewed tag, through your own workflow, with a second person's approval, and that users can check where it came from.

## The attacks

- **A stolen registry token.** A long-lived token publishes from anywhere.
  In 2025 the Shai-Hulud worm spread through npm by stealing maintainers' tokens and publishing infected versions of their packages
  ([GitHub](https://github.blog/security/supply-chain-security/our-plan-for-a-more-secure-npm-supply-chain/)).
- **A forgotten token next to trusted publishing.** The Ultralytics project had moved to trusted publishing, yet an older token the workflow could still reach was used to upload malicious versions with no matching activity in the repository
  ([PyPI analysis](https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/)).
- **An artefact that differs from the source.** In 2024 the xz backdoor was partly in the release tarballs only, not in the git repository
  ([report](https://www.openwall.com/lists/oss-security/2024/03/29/4)).
  Provenance, and rebuilding from the tag and comparing, expose that kind of difference.
- **A release replaced after the fact.** Without immutable releases, whoever gets write access can swap the assets of a version users already trust.

## The measures

- Trusted publishing instead of tokens, from release tags and allowed refs only:
  [H-RL-01](../../../hardening-audit/checks/H-RL-01.md), [H-RL-02](../../../hardening-audit/checks/H-RL-02.md), [H-RL-08](../../../hardening-audit/checks/H-RL-08.md), [H-RL-10](../../../hardening-audit/checks/H-RL-10.md).
- A second release manager's approval, and an upload job that only uploads:
  [H-RL-11](../../../hardening-audit/checks/H-RL-11.md), [H-RL-12](../../../hardening-audit/checks/H-RL-12.md).
- Releases users can verify and nobody can change:
  [H-RL-03](../../../hardening-audit/checks/H-RL-03.md), [H-RL-05](../../../hardening-audit/checks/H-RL-05.md), [H-RL-07](../../../hardening-audit/checks/H-RL-07.md), [H-RL-09](../../../hardening-audit/checks/H-RL-09.md), [H-RL-13](../../../hardening-audit/checks/H-RL-13.md).
- Clean staging, and content syncs through reviewed pull requests:
  [H-RL-04](../../../hardening-audit/checks/H-RL-04.md), [H-RL-06](../../../hardening-audit/checks/H-RL-06.md).

## Before you start

Trusted publishing is configured on the registry, by someone who owns the package there, and the old token is revoked only after the first release through the new route has worked.
A second approver means a release can wait for that person; agree who they are before the next release, not during it.
