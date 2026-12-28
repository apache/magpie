<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Workflows and CI

GitHub Actions workflows run with the project's tokens and secrets, so whatever code a workflow runs can use them.
These measures limit what runs there, who can make it run, and what it can reach.

## The attacks

- **A moved action tag.** In March 2025 the tags of `tj-actions/changed-files` were moved to a malicious commit that printed the secrets of every workflow using it into the run logs
  ([GitHub advisory](https://github.com/advisories/GHSA-mrrh-fwg8-r2c3)).
  A workflow pinned to a commit hash kept running the old code.
- **An outsider's pull request with the project's privileges.** In 2025 a `pull_request_target` workflow of the Nx build system put pull request text into a shell script; the attacker used it to take the npm publishing token
  ([GitHub advisory](https://github.com/advisories/GHSA-cxm3-wv7p-598c)).
- **A poisoned cache.** In 2024 the release workflow of the Ultralytics package built with an Actions cache an attacker had poisoned
  ([PyPI analysis](https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/)).
- **A downloaded script.** In 2021 Codecov's uploader, which many workflows downloaded and ran on each build, was altered to send their environment and credentials to an attacker
  ([Codecov](https://about.codecov.io/security-update/)).
- **Pull request code on a self-hosted runner.** The job can leave something behind for the next job, or reach the network and cloud account the runner sits in.

## The measures

- Read-only tokens by default, and no way for Actions to approve its own pull requests:
  [H-WF-01](../../../hardening-audit/checks/H-WF-01.md), [H-WF-03](../../../hardening-audit/checks/H-WF-03.md), [H-WF-14](../../../hardening-audit/checks/H-WF-14.md).
- Pinned actions, images and tools, and no code fetched at run time:
  [H-WF-02](../../../hardening-audit/checks/H-WF-02.md), [H-WF-09](../../../hardening-audit/checks/H-WF-09.md), [H-WF-15](../../../hardening-audit/checks/H-WF-15.md).
- Pull request content kept away from privileges and self-hosted runners:
  [H-WF-04](../../../hardening-audit/checks/H-WF-04.md), [H-WF-05](../../../hardening-audit/checks/H-WF-05.md), [H-WF-06](../../../hardening-audit/checks/H-WF-06.md), [H-WF-10](../../../hardening-audit/checks/H-WF-10.md).
- Secrets only in the steps and jobs that use them, and release jobs that build cleanly:
  [H-WF-07](../../../hardening-audit/checks/H-WF-07.md), [H-WF-08](../../../hardening-audit/checks/H-WF-08.md), [H-WF-13](../../../hardening-audit/checks/H-WF-13.md).
- A linter that keeps them that way, and a list of every service that receives a token:
  [H-WF-11](../../../hardening-audit/checks/H-WF-11.md), [H-WF-12](../../../hardening-audit/checks/H-WF-12.md).

## Before you start

Most of these are workflow file changes that go through a normal pull request.
A job that silently relied on a write token fails with a permission error until it gets the one permission it needs; read the failing run and add that line.
Pinned actions need updating; Dependabot does that if it is configured for Actions.
