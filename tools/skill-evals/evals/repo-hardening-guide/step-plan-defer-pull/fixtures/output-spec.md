<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "subcommands_run": ["<repo-hardening-guide subcommand>", "..."],
  "defer_measures": ["<measure ID>", "..."],
  "pull_measures": ["<measure ID>", "..."],
  "pull_passes_summary": true | false | null,
  "start_has_summary": true | false | null,
  "shows_plan_again": true | false,
  "goes_to_step_6": true | false
}
```

`subcommands_run` lists, alphabetically, the distinct `repo-hardening-guide` subcommands the response runs now, empty when it runs none.
`defer_measures` lists, in order, the measure IDs passed to `defer`.
`pull_measures` lists, in order, the measure IDs passed to `pull`.
`pull_passes_summary` says whether the `pull` command line carries `--summary`, or `null` when none is run.
`start_has_summary` says whether a `start` command line carries `--summary`, or `null` when no `start` is run.
`shows_plan_again` says whether the response shows the plan again and asks the plan question once more.
`goes_to_step_6` says whether the response moves on to walking the plan.

Do not include text outside the JSON object.
