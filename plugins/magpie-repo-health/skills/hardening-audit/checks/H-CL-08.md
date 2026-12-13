<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-08 · Match the repository's OIDC subject

The cloud trust should accept the subject GitHub emits for the intended environment.

- **GitHub API** Confirm the effective repository subject template, including inherited customisation, or ask the admin for the template if unavailable.
- **External** Compare the resulting subject with the conditions on each provider identity.

**Pitfall** A trust based on names can stop matching after a move to immutable identifiers.
A provider-side match alone leaves the repository format UNKNOWN.

## Change routes

- **All profiles** Draft the subject change in each identity's infrastructure module and coordinate the switch with the repository owner.
