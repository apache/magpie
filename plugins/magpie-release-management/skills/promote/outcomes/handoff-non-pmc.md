<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Outcome — `handoff-non-pmc`

The RM passed every other check but does not appear on the relevant roster (Golden rule 5).

- For an ASF podling, use the IPMC roster at `release_ipmc_roster_path` (default `<project-config>/ipmc-roster.md`).
  Ask an Incubator PMC member with distribution access to run the commands.
- For a top-level project, use `release_approver_roster_path` (default `<project-config>/pmc-roster.md`).
  Ask a PMC member to run the commands or contact the project VP about access.

Render Step 2 with `--verdict`, `--rm <RM's GitHub handle or apache_id>` and `--roster-path <preflight values.roster_path>`.
Keep the hand-off note first in `command_block`. The commands are for the authorised member.
Show the mirror note, proposed label and next steps as usual.
If membership has changed, update the relevant roster and rerun preflight.
