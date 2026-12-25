<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-10 · Start uploads from the default branch

The copy of the upload workflow that runs is the one in the tag, so a reviewed start workflow on the default branch should check the tag and dispatch the upload, and the upload should check that start.

- **Files** Find a workflow that dispatches the upload workflow, and in the upload workflow a step that reads the starting run through the Actions API.

**Pitfall** A tag cut from a branch with a weakened upload workflow runs the weakened copy unless the upload refuses runs nobody started from the default branch.

## Change routes

- **All profiles** Propose a workflow PR splitting the upload into a start workflow on the default branch and an upload workflow it dispatches on the tag.
