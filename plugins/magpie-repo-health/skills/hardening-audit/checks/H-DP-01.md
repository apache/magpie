<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-DP-01 · Cover every dependency ecosystem

Group version updates by ecosystem with a four-to-seven-day cooldown and group security updates separately.

- **Files** Map Actions and package manifests to Dependabot directories or Renovate rules.
  Check each group's coverage and delay alongside zizmor's `dependabot-cooldown` findings.
  For each confirmed release branch, Dependabot needs a `github-actions` block with `target-branch` set to that branch, grouped, with a cooldown of four to seven days.
  Renovate needs the branch to match `baseBranchPatterns` or `baseBranches` and `github-actions` not left out of `enabledManagers`.
  Both bots read their configuration only from the default branch, so the configuration is read there and never from the release branch.
  A Renovate file in JSON5 (or JSON with comments) is not parsed, and its branch coverage stays undecided.

**Pitfall** A weekly schedule can still select a version published minutes before the run.

## Change routes

- **All profiles** Propose a `dependabot.yml` or Renovate PR covering missed directories, groups and cooldowns.
