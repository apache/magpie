<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-07 · Retire idle identities and keys

Remove cloud access that no workflow still needs.

- **Files** Collect identity references from login steps, reusable workflows and scheduled release jobs.
- **External** Reconcile those references with discovered identities, static credential metadata and last-use records.

**Pitfall** A missing timestamp may mean the provider has no history.
Confirm infrequent use with the owner before treating an identity as idle.

## Change routes

- **All profiles** Draft removal of confirmed unused identities and grants in infrastructure code and list any keys the administrator must retire.
