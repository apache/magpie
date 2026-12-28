<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-04 · Wait for CI on the reviewed commit

The default branch requires a named check before merge, including when auto-merge is available.

## Why it matters

**What it is.** A rule that a pull request can merge only after named CI checks have passed, with auto-merge tied to the commit those checks ran on.

**What it protects.** The default branch, from code whose tests failed or never ran.

**If you skip it.** A pull request can be merged while its checks are still running or after they failed.
A script that arms auto-merge and then pushes again can get a commit merged that nobody reviewed, or before its checks finished.

**Before you turn it on.** Every pull request waits for the required checks, so a slow or flaky check slows every merge.
A required check that no job reports, after a job rename or because a path filter skipped it, leaves pull requests waiting for good.
Scripts that enable auto-merge need to pin it to the head commit (`--match-head-commit`), and a repository admin sets the rule.

## How it is checked

- **GitHub API** Inspect required status checks on the default branch and `allow_auto_merge` in `repo-settings`.
- **Files** Trace each script that enables auto-merge for a head SHA constraint such as `--match-head-commit` and a disable step before a later push.

**Pitfall** A push from the same account can leave auto-merge armed for a different commit.

## Change routes

- `self-admin` Propose the required checks and auto-merge option through the API and fix scripts by PR.
- `delegated` Draft an admin request for the check names and merge option alongside the script PR.
- `asf` Propose the required checks and `github.pull_requests.allow_auto_merge` in `.asf.yaml` with the script changes.
