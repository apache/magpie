<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-06 · Gate access to private runners

Before review, PR code runs only on GitHub-hosted runners.

## Why it matters

**What it is.** Jobs that run pull request code before anyone has reviewed it use GitHub-hosted runners, and self-hosted or cloud runners run only after a review or an environment approval.

**What it protects.** The machines behind your self-hosted runners, and the networks, caches and cloud accounts they can reach.

**If you skip it.** Anyone who opens a pull request can run code on your own machine.
That code can leave something behind for the next job there, or reach the network and cloud account the runner sits in.

**Before you turn it on.** Builds that need your own hardware run on pull requests only after a maintainer's review or approval, so contributors wait longer for those results.
Check every job that runs pull request code, not only the deployment jobs, since an earlier build job is exposed too.
The change is a workflow pull request.

## How it is checked

- **Files** Resolve `runs-on` through matrices and reusable workflows and trace the approval that must complete before a self-hosted or cloud job starts.

**Pitfall** A review on a later deployment job leaves an earlier build on a private runner exposed.

## Change routes

- **All profiles** Propose a workflow PR moving unreviewed jobs to hosted runners and comment each runner choice.
