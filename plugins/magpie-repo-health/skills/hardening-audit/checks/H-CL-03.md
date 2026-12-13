<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-03 · Separate identities by purpose

Each identity should write only the resources needed for one CI task.

- **External** Map each identity to its job and inspect effective grants, denies and resource scopes for wildcard writes and shared roles.

**Pitfall** A narrowly scoped storage grant does little if a second inherited role allows writes across the account.

## Change routes

- **All profiles** Draft separate role definitions in infrastructure code with explicit write actions and resource targets.
