<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-07 · Document credential rotation

Responders need a procedure for containing a leak and verifying revocation.

Check for rotation, deletion of affected logs, audit log review and confirmation that the old credential no longer works.
The audit log review needs logs to review: the cloud audit logs of [H-CL-13](H-CL-13.md) and the GitHub organization audit log kept by [H-MN-06](H-MN-06.md).

- **External** Locate those steps in the project's published procedure if it hosts the runbook outside the repository.
- **GitHub API** For a repository runbook, check the current version for the same steps through a permitted read or ask its owner to confirm them.

Record what each source confirms.
One current runbook is enough if the owner confirms it is the only copy.
An inaccessible source with no such confirmation remains UNKNOWN.

**Pitfall** A successful login with a replacement says nothing about revocation of the old credential.
Review the procedure without retrieving or trying credentials.

## Change routes

- **All profiles** Propose a runbook PR filling in the missing steps and naming who confirms revocation.
