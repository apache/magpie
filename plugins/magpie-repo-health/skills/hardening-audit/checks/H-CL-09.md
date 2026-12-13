<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-09 · Declare the resources CI uses

Terraform or OpenTofu code separates administrator-managed access from CI-managed workloads.

- **Files** Inspect both layers for pinned providers and committed lock files covering CI and maintainer platforms.
- **External** Reconcile live identities, trust, state storage and deployment targets with their declarations.

**Pitfall** A checked-in module can describe only part of the live deployment, leaving a manually created role unaccounted for.

## Change routes

- **All profiles** Draft additions in the infrastructure repository, placing federation, plan and apply identities and the backend in the access layer, and publishing identities in the workload layer.
