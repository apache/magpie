<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-06 · Require the right code owners

Changes to `.github/`, settings files and release scripts need approval from their owners.

- **Files** Resolve the last matching pattern for each path in the base branch's effective `CODEOWNERS` file, checking `.github/`, the root and `docs/` in that order.
- **GitHub API** Verify the default branch requires code-owner review and the named owners have write access.

**Pitfall** A later catch-all can silently replace a specialist team, even for `CODEOWNERS` itself.

## Change routes

- `self-admin` Correct the patterns by PR and propose the code-owner review rule through the API.
- `delegated` Propose the pattern changes by PR and draft an admin request to require code-owner approval.
- `asf` Include the patterns and the `.asf.yaml` review rule in the PR.
