<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-DP-02 · Pin CI tools and commit lock files

The same commit should select the same dependencies and build tools on a fresh runner.

## Why it matters

**What it is.** Lock files are committed and the install steps use them, and CI tools are installed at exact versions.

**What it protects.** Your build, from dependency versions nobody chose.

**If you skip it.** A build without a lock file installs whatever is newest at that moment, so a malicious release published minutes earlier runs in your CI with its secrets.
In 2025 the Shai-Hulud worm published infected versions of many npm packages using their maintainers' stolen tokens
([GitHub](https://github.blog/security/supply-chain-security/our-plan-for-a-more-secure-npm-supply-chain/)).

**Before you turn it on.** Dependency updates become explicit pull requests that change the lock file, which someone reviews and merges.
Install steps need their locked mode, such as `npm ci`, or they resolve versions afresh and ignore the file.
For a library, the lock file fixes what your CI tests against, not what your users install.

## How it is checked

- **Files** Match each manifest to its tracked lock file and follow setup actions and shell installs to the versions actually selected.

**Pitfall** A committed lock file can be ignored by an install step that resolves dependencies afresh.

## Change routes

- **All profiles** Include missing lock files, locked install options and exact CI tool versions in a PR.
