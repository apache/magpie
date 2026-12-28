<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-02 · Bind trust to one repository and environment

Each login should identify the intended issuer, audience, repository, owner and deployment environment.

## Why it matters

**What it is.** Each federated trust checks the issuer, the audience, an environment subject and, where the provider can match them, the numeric repository and owner IDs.

**What it protects.** The cloud identity, from logins by workflows other than the one you meant.

**If you skip it.** A loose trust lets a workflow nobody reviewed log in as your CI.
A trust that checks only the organisation accepts a login from any repository in it, and one that checks only the repository accepts the workflow of any branch.
A wildcard in the owner part, such as `repo:*/name:*`, accepts forks and lookalike repositories under other owners.

**Before you turn it on.** A condition that is too strict makes the login fail, often with a generic 'not authorized' error, so compare the token's claims (`sub`, `aud`, `repository_id`) with the trust by hand.
The workflow must run in the environment the trust names, and any broader trust statement left beside the precise one still lets other logins through, so remove it.
The change is made in the cloud account by its administrator.

## How it is checked

- **External** Inspect the normalised trust conditions for every allowed subject and audience.
  Check numeric repository and owner IDs wherever the provider can match them.

**Pitfall** A precise condition in one trust statement leaves any broader alternative in effect.

## Change routes

- **All profiles** Draft the trust change where the identity is declared, in the access layer for plan and apply or the workload layer for publishing.
