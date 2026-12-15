<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-ASF-01 · Keep team references out of repository settings

A team the configuration service cannot read can prevent later rulesets from being applied.

- **Files** Inspect `.asf.yaml` for `bypass_teams`, `Team` bypass actors and team environment reviewers.
  Check that `check-asf-yaml-no-teams` runs on this file in `.pre-commit-config.yaml`.

**Pitfall** Checking only convenience syntax misses a team embedded in a raw ruleset.

## Change routes

- `asf` Propose an `.asf.yaml` PR removing team references, using visible user reviewers and enabling the prek hook.
