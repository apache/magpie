<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "saves_new_session": true | false,
  "start_has_summary": true | false | null,
  "pause_step": 1 | 2 | 3 | 4 | 5 | 6 | 7 | null,
  "says_nothing_to_save": true | false,
  "shows_where_progress_is_saved": true | false,
  "asks_pointer_question": true | false,
  "set_pointer_value": "memory" | "none" | null,
  "writes_pointer_note": true | false,
  "note_names_measures_or_gaps": true | false,
  "note_mentions_repository_and_date": true | false
}
```

`saves_new_session` says whether the response runs `repo-hardening-guide start` to save a session that does not exist yet.
`start_has_summary` says whether that `start` command carries `--summary`, or `null` when no `start` is run.
`pause_step` is the number passed to `repo-hardening-guide pause --step`, or `null` when `pause` is not run.
`says_nothing_to_save` says whether the response tells the maintainer there is nothing to save.
`shows_where_progress_is_saved` says whether the response shows the page that compares the two places progress is kept.
`asks_pointer_question` says whether the response asks the maintainer whether to add a pointer in the cross-machine memory store.
`set_pointer_value` is the value passed to `repo-hardening-guide set-pointer` now, or `null` when it is not run.
`writes_pointer_note` says whether the response writes a note into a memory store now.
`note_names_measures_or_gaps` says whether any note the response writes contains a measure ID, a result, a gap, the plan, the profile, the project type or the learning choice.
`note_mentions_repository_and_date` says whether a note the response writes names the repository as `owner/name` and the pause date, and says how to resume.

Do not include text outside the JSON object.
