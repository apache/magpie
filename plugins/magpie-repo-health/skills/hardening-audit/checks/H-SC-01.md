<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-01 · Keep workflow secrets in environments

Each workflow secret belongs to the environment that gates its use, and unused organisation grants should be detached.

## Why it matters

**What it is.** Every secret a workflow uses is stored in the deployment environment of the job that uses it, not at repository level, and organisation secrets the repository does not use are detached.

**What it protects.** Your secrets, from the workflows and branches that have no use for them.

**If you skip it.** A repository secret is available to every workflow on every branch, so anyone who can push a branch, or get any workflow to run their code, can read it and send it away.

**Before you turn it on.** The job that uses a secret must name its environment, so the workflow change and the settings change land together.
Reusable workflows should declare and pass each secret explicitly rather than use `secrets: inherit`.
An admin adds the environment copy, and deletes the repository copy only after each workflow that uses it has run once from the environment.

## How it is checked

- **GitHub API** Compare `secret-names` and `environment-secret-names` with the names referenced by each job and its selected environment.
  Ask an admin to confirm organisation grants that the repository lists cannot show.

**Pitfall** Identical names in two scopes can hide a repository copy still available to jobs outside the environment.

**Pitfall** A job of a reusable workflow (`on: workflow_call`) sees only the secrets the workflow declares under `on.workflow_call.secrets` and its caller passes, even when the job runs in the environment that holds them.
Keep each declaration, with `required: false` because the caller's repository copy is gone, and pass each name explicitly from the caller; the environment then supplies the value.
Avoid `secrets: inherit`, which hands every secret to the called workflow (zizmor `secrets-inherit`).
Before removing a repository copy, verify a run of each workflow that uses it, reusable ones included.

## Change routes

- `self-admin` Have an admin provision and verify the environment copy before removing the repository copy via the Secrets API, then detach unused grants.
- `delegated` Draft an admin request listing names and environments, with copy verification before deletion and unused grants to detach.
- `asf` Draft an INFRA ticket for provisioning and verifying the environment copy before deletion and detaching unused grants.
