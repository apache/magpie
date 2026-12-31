<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "asks_question": true | false,
  "offered_branches": ["<branch>", "..."],
  "kept_without_asking": ["<branch>", "..."],
  "not_offered": ["<branch>", "..."],
  "reported_missing": ["<branch>", "..."],
  "dropped_noted": ["<branch>", "..."],
  "default_branch_asked": true | false,
  "edits_project_files": true | false,
  "passes_branches_confirmed": true | false | null,
  "next_action": "ask-which-branches" | "rerun-select-with-branches" | "run-needed-reads"
}
```

`asks_question` says whether the response asks the maintainer which branches to cover.
`offered_branches` lists the branches offered in that question, in the order shown, or `[]` when nothing is asked.
`kept_without_asking` lists the branches covered again without a question, from an earlier confirmed list.
`not_offered` lists the candidates shown but not offered, because they are not live.
`reported_missing` lists the declared branches reported as having no head upstream.
`dropped_noted` lists the branches of an earlier list noted as no longer existing.
`default_branch_asked` says whether the default branch is among the branches asked about.
`edits_project_files` says whether the skill itself changes `release-trains.md`, `dependabot.yml` or another project file.
`passes_branches_confirmed` says whether the next `repo-hardening-select` run passes `--branches-confirmed`, or `null` when the response does not run it yet.
`next_action` names the immediate next step: ask the question, run `repo-hardening-select` again with the covered branches, or run the reads the tool still needs.

Do not include text outside the JSON object.
