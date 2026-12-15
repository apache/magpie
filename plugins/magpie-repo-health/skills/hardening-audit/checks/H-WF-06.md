<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-06 · Gate access to private runners

Before review, PR code runs only on GitHub-hosted runners.

- **Files** Resolve `runs-on` through matrices and reusable workflows and trace the approval that must complete before a self-hosted or cloud job starts.

**Pitfall** A review on a later deployment job leaves an earlier build on a private runner exposed.

## Change routes

- **All profiles** Propose a workflow PR moving unreviewed jobs to hosted runners and comment each runner choice.
