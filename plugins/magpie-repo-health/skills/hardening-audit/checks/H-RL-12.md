<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-12 · Keep the identity token in the upload job

Only the job that uploads to a package registry should be able to request an identity token, and that job should not build.

- **Files** In each workflow that uploads to a package registry, check that `id-token: write` appears on upload jobs only, never at the workflow level, and that no upload job builds.

**Pitfall** A build step in the upload job runs project code while the job can mint a token the registry trusts.

## Change routes

- **All profiles** Propose a workflow PR moving the build into its own job without the identity token and passing the files as an artifact.
