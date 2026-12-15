<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-04 · Exclude unused services

CI identities should have no access to services outside their purpose.

- **External** Compare the required services with explicit denies where supported, otherwise check for grants at every scope, including parent scopes.

**Pitfall** An empty project-level binding list can hide an inherited organisation grant.

## Change routes

- **All profiles** Draft explicit denies in infrastructure code where available and remove unintended grants at their source elsewhere.
