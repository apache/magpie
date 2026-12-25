<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-ASF-01 · Keep team references out of repository settings

A team the configuration service cannot read can prevent later rulesets from being applied.

## Why it matters

<!-- asf-only -->
**What it is.** `.asf.yaml` names no GitHub teams: no `bypass_teams`, no `Team` bypass actors and no team environment reviewers, and a prek hook keeps it that way.

**What it protects.** Every other rule in `.asf.yaml`, which protects nothing unless it is applied.

**If you skip it.** The configuration service cannot read GitHub teams, so a team named in `.asf.yaml` can prevent later rulesets from being applied while the file still looks right.
The error goes to the commits@ list, not to the person who merged the change.

**Before you turn it on.** Environment reviewers are named as individual users, so the file changes when the people do.
A rule that needs a team, such as restricting who may create release tags (H-RL-08), goes to INFRA as a ticket instead.
The `check-asf-yaml-no-teams` hook runs for everyone who has the project's prek hooks installed.
<!-- /asf-only -->

## How it is checked

- **Files** Inspect `.asf.yaml` for `bypass_teams`, `Team` bypass actors and team environment reviewers.
  Check that `check-asf-yaml-no-teams` runs on this file in `.pre-commit-config.yaml`.

**Pitfall** Checking only convenience syntax misses a team embedded in a raw ruleset.

## Change routes

- `asf` Propose an `.asf.yaml` PR removing team references, using visible user reviewers and enabling the prek hook.
