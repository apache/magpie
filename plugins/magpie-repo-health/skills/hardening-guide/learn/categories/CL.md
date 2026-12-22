<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Cloud

Some projects' CI logs into a cloud account to store artefacts, run tests or deploy a website.
These measures cover the cloud side of that login: whom the account trusts, what each identity may do, and how the setup is changed.
A project whose CI reaches no cloud account has nothing to do here.

## The attacks

- **A static cloud key in a secret.** It works from anywhere until rotated, so a single leak, such as the secrets printed by the compromised `tj-actions/changed-files` action
  ([GitHub advisory](https://github.com/advisories/GHSA-mrrh-fwg8-r2c3)), hands over the account.
- **A trust that is too loose.** Federated identity is only as strict as its conditions.
  A trust that checks only the organisation accepts a login from any repository in it.
  A trust that checks only the repository accepts the workflow of any branch, reviewed or not.
  A wildcard in the owner part, such as `repo:*/name:*`, accepts forks and lookalike repositories under other owners.
- **An identity that can do everything.** A CI identity with wildcard permissions turns a compromised test job into a compromised account.
- **Overwritten artefacts.** Without versioning, a stolen write credential can replace published files, and the original is gone.

## The measures

- Federated login only, bound to one repository and environment, with the subject format the repository uses:
  [H-CL-01](../../../hardening-audit/checks/H-CL-01.md), [H-CL-02](../../../hardening-audit/checks/H-CL-02.md), [H-CL-08](../../../hardening-audit/checks/H-CL-08.md).
- One narrow identity per purpose, short sessions, and nothing left over:
  [H-CL-03](../../../hardening-audit/checks/H-CL-03.md), [H-CL-04](../../../hardening-audit/checks/H-CL-04.md), [H-CL-05](../../../hardening-audit/checks/H-CL-05.md), [H-CL-07](../../../hardening-audit/checks/H-CL-07.md).
- Published storage that keeps earlier versions:
  [H-CL-06](../../../hardening-audit/checks/H-CL-06.md).
- The setup itself as reviewed code, planned and applied separately, with drift detection:
  [H-CL-09](../../../hardening-audit/checks/H-CL-09.md), [H-CL-10](../../../hardening-audit/checks/H-CL-10.md), [H-CL-11](../../../hardening-audit/checks/H-CL-11.md), [H-CL-12](../../../hardening-audit/checks/H-CL-12.md).

## Before you start

Cloud changes need someone with administrator rights on the account, and the guide drafts them for that person rather than making them.
Order matters: the cloud trust must exist before the workflow that relies on it is merged, and the old key is deleted only after the new login has worked.
A trust condition that is too strict makes the login fail; the job's error names the claim that did not match.
