<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-12 · Keep the identity token in the upload job

Only the job that uploads to a package registry should be able to request an identity token, and that job should not build.

## Why it matters

**What it is.** Only the job that uploads to a package registry can request an identity token, and that job does not build what it uploads.

**What it protects.** The token the registry trusts, from the project's build code and its dependencies.

**If you skip it.** A build step runs project and dependency code while the job can mint a token the registry trusts, so a malicious dependency or build script can publish under your name.

**Before you turn it on.** The build moves into a job of its own and hands its files to the upload job as an artifact, so the release workflow gains a job.
`id-token: write` moves from the workflow level to the upload job.
The change is a workflow pull request.

## How it is checked

- **Files** In each workflow that uploads to a package registry, check that `id-token: write` appears on upload jobs only, never at the workflow level, and that no upload job builds.

**Pitfall** A build step in the upload job runs project code while the job can mint a token the registry trusts.

## Change routes

- **All profiles** Propose a workflow PR moving the build into its own job without the identity token and passing the files as an artifact.
