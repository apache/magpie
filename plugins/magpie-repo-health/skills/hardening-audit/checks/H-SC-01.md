<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-01 · Keep workflow secrets in environments

Each workflow secret belongs to the environment that gates its use, and unused organisation grants should be detached.

- **GitHub API** Compare `secret-names` and `environment-secret-names` with the names referenced by each job and its selected environment.
  Ask an admin to confirm organisation grants that the repository lists cannot show.

**Pitfall** Identical names in two scopes can hide a repository copy still available to jobs outside the environment.

## Change routes

- `self-admin` Have an admin provision and verify the environment copy before removing the repository copy via the Secrets API, then detach unused grants.
- `delegated` Draft an admin request listing names and environments, with copy verification before deletion and unused grants to detach.
- `asf` Draft an INFRA ticket for provisioning and verifying the environment copy before deletion and detaching unused grants.
