<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-DP-01 · Cover every dependency ecosystem

Group version updates by ecosystem with a four-to-seven-day cooldown and group security updates separately.

- **Files** Map Actions and package manifests to Dependabot directories or Renovate rules.
  Check each group's coverage and delay alongside zizmor's `dependabot-cooldown` findings.

**Pitfall** A weekly schedule can still select a version published minutes before the run.

## Change routes

- **All profiles** Propose a `dependabot.yml` or Renovate PR covering missed directories, groups and cooldowns.
