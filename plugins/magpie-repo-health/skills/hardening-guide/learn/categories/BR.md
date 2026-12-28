<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Branches and review

The default branch and the release tags are what your users get.
These measures make sure every change to them passed through a reviewed pull request and that nobody can rewrite them afterwards.

## The attacks

- **A direct push.** A stolen maintainer token lets an attacker push a commit that no one reviewed; rules that require an approved pull request turn it into a pull request someone has to approve.
  In 2021 two unreviewed commits were pushed to the PHP source repository under two core developers' names, through a compromise of the project's own git server
  ([announcement](https://news-web.php.net/php.internals/113838)).
  Required signed commits would have shown that the authorship was forged.
- **A moved tag.** If a release tag can be force-pushed, `v1.2.0` can point at different code tomorrow, and everyone who builds from it gets that code.
- **A quiet change to CI.** A pull request that edits `.github/workflows/` can change what runs with the project's secrets; a reviewer unfamiliar with CI may approve it as routine.
- **Approve, then push.** Without "dismiss stale approvals" and "last push needs approval", an author can get a harmless change approved and push something else before merging.

## The measures

- Reviewed pull requests only, with no force-push or deletion, on the default and release branches:
  [H-BR-01](../../../hardening-audit/checks/H-BR-01.md), [H-BR-02](../../../hardening-audit/checks/H-BR-02.md), [H-BR-03](../../../hardening-audit/checks/H-BR-03.md).
- Required checks, and code owners for CI and release files:
  [H-BR-04](../../../hardening-audit/checks/H-BR-04.md), [H-BR-05](../../../hardening-audit/checks/H-BR-05.md), [H-BR-06](../../../hardening-audit/checks/H-BR-06.md).
- Tags and publishing branches nobody can move:
  [H-BR-07](../../../hardening-audit/checks/H-BR-07.md), [H-BR-09](../../../hardening-audit/checks/H-BR-09.md).
- Fewer people who can change the rules, and signed commits:
  [H-BR-10](../../../hardening-audit/checks/H-BR-10.md), [H-BR-08](../../../hardening-audit/checks/H-BR-08.md).

## Before you start

These rules change how everyone works.
A maintainer who pushed small fixes directly now opens a pull request, and a bot that pushed directly needs its own route.
Agree the change with the other maintainers before the guide turns it on.

<!-- asf-only -->
Under the ASF profile these rules are set in `.asf.yaml`.
A commit-then-review project is not pressed to require approved pull requests: the guide asks how the project reviews changes and moves H-BR-01 and H-BR-06 accordingly
(see [Hardening levels](../../../../../../docs/repo-health/hardening-levels.md#review-then-commit-and-commit-then-review-asf)).
<!-- /asf-only -->
