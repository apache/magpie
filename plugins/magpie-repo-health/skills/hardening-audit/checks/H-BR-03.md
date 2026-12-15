<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-03 · Protect branch history

The default branch and each release branch must resist both force pushes and deletion.

- **GitHub API** Match the full branch names against the include and exclude patterns of active rulesets.
  Look for both `non_fast_forward` and `deletion` and inspect bypasses for each.

**Pitfall** A rule covering the current release by name can leave the next release branch unprotected.

## Change routes

- `self-admin` Propose both restrictions in an API ruleset covering the default and release patterns.
- `delegated` Draft an admin request with the missing restriction and affected branch patterns.
- `asf` Add both rules under `github.rulesets` in an `.asf.yaml` PR.
