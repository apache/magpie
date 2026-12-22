<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Secrets and cloud credentials

A secret is any credential a workflow uses: a registry token, a deploy key, a cloud key.
These measures decide which jobs can read each secret, and replace stored secrets with credentials that expire on their own.

## The attacks

- **A secret any branch can read.** A repository secret is available to every workflow on every branch.
  Anyone who can push a branch, or get a workflow to run their code, can print it.
- **A leaked long-lived key.** A key copied out of a log or a compromised job keeps working until someone rotates it.
  In the Ultralytics case, an old PyPI token the workflow could still reach was used to upload a second round of malicious versions
  ([PyPI analysis](https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/)).
- **Secrets swept up by a compromised step.** The `tj-actions/changed-files` compromise printed whatever secrets the job had into its logs
  ([GitHub advisory](https://github.com/advisories/GHSA-mrrh-fwg8-r2c3)); a job that had none lost none.

## The measures

- Secrets in deployment environments that only reviewed branches can use, with reviewers on publishing:
  [H-SC-01](../../../hardening-audit/checks/H-SC-01.md), [H-SC-02](../../../hardening-audit/checks/H-SC-02.md), [H-SC-06](../../../hardening-audit/checks/H-SC-06.md), [H-SC-08](../../../hardening-audit/checks/H-SC-08.md).
- Federated identity instead of stored cloud keys:
  [H-SC-03](../../../hardening-audit/checks/H-SC-03.md).
- Fewer secrets, with less power, and a plan for when one leaks:
  [H-SC-04](../../../hardening-audit/checks/H-SC-04.md), [H-SC-05](../../../hardening-audit/checks/H-SC-05.md), [H-SC-07](../../../hardening-audit/checks/H-SC-07.md).

## Before you start

Moving a secret into an environment means the job that uses it must name that environment, so the workflow change and the settings change land together.
A required reviewer on the publishing environment adds an approval click to every release; make sure more than one person can give it.
Never paste a secret's value into the conversation: the guide and the apply skill only ever handle secret names.
