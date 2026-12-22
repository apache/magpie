<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-03 · Keep checkout credentials out of read-only jobs

A job that never pushes has no reason to retain checkout credentials.

## Why it matters

**What it is.** Each `actions/checkout` step sets `persist-credentials: false`, so the token it used is not left in the local git configuration, unless the job pushes.

**What it protects.** The token the checkout used, usually the job's `GITHUB_TOKEN`.

**If you skip it.** By default the token stays in the job's git configuration for the rest of the job, where any later step can read it.
With older checkout versions it sits in `.git/config` inside the working directory, so an artifact of that directory can carry it out.

**Before you turn it on.** A job that later runs `git push` or another authenticated git command fails until it keeps the credentials or logs in just before that command.
A second checkout in the same job needs the option too.
The change is a workflow pull request.

## How it is checked

- **Files** Inspect every `actions/checkout` invocation for `persist-credentials: false` and trace any exception to a push in that job.
  Cross-check zizmor's `artipacked` findings.

**Pitfall** A second checkout for documentation or tooling has its own credential setting.

## Change routes

- **All profiles** Set the option on each affected checkout in a workflow PR and explain any push exception.
