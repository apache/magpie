<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-DP-02 · Pin CI tools and commit lock files

The same commit should select the same dependencies and build tools on a fresh runner.

- **Files** Match each manifest to its tracked lock file and follow setup actions and shell installs to the versions actually selected.

**Pitfall** A committed lock file can be ignored by an install step that resolves dependencies afresh.

## Change routes

- **All profiles** Include missing lock files, locked install options and exact CI tool versions in a PR.
