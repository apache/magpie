<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-11 · Protect infrastructure state

The remote backend needs encryption, version history and locking, with state writes reserved for apply.

- **Files** Inspect infrastructure code for a remote backend configuration.
- **External** Inspect backend settings and effective permissions for both identities, including access to lock objects, without retrieving state contents.

**Pitfall** A plan role with write access to the state prefix may also control the lock.

## Change routes

- **All profiles** Draft backend and access policy changes in the administrator-managed layer, keeping plan read-only.
