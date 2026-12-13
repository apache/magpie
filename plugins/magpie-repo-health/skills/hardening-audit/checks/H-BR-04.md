<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-04 · Wait for CI on the reviewed commit

The default branch requires a named check before merge, including when auto-merge is available.

- **GitHub API** Inspect required status checks on the default branch and `allow_auto_merge` in `repo-settings`.
- **Files** Trace each script that enables auto-merge for a head SHA constraint such as `--match-head-commit` and a disable step before a later push.

**Pitfall** A push from the same account can leave auto-merge armed for a different commit.

## Change routes

- `self-admin` Propose the required checks and auto-merge option through the API and fix scripts by PR.
- `delegated` Draft an admin request for the check names and merge option alongside the script PR.
- `asf` Propose the required checks and `github.pull_requests.allow_auto_merge` in `.asf.yaml` with the script changes.
