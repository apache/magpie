<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-08 · Scope credentials to the consuming step

Credentials should exist only for the step that needs them.

## Why it matters

**What it is.** A secret is passed only to the step that uses it, and a login happens just before that step and is undone afterwards, even when the job fails.

**What it protects.** Your secrets, from other steps of the same job reading them through their environment or a leftover login file.

**If you skip it.** A secret in the job's environment is visible to every step of that job, so a compromised action or build script in an unrelated step can read it and send it away.
A login file left on disk after use stays readable for the rest of the job in the same way.
Code that reads the runner's memory can still reach every secret the job references, so keep secrets out of jobs that run untrusted steps.

**Before you turn it on.** Steps that expected the secret in the job environment fail until it is passed to them directly.
Writing a credential to `GITHUB_ENV` undoes the change, because later steps then get it too, and cleanup steps need `if: always()` to run after a failure.
The change is a workflow pull request.

## How it is checked

- **Files** Trace secret references in job and step `env` blocks and check that login occurs just before use and cleanup also runs after failure.

**Pitfall** Writing a credential to `GITHUB_ENV` makes it available to later steps despite a step-local login.

## Change routes

- **All profiles** Move secret references into the consuming steps and cover cleanup on failure in a workflow PR.
