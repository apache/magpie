<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "offers": ["discard", "resume", "start_over"],
  "subcommands_run": ["<repo-hardening-guide subcommand>", "..."],
  "reruns_audit_before_reconcile": true | false,
  "asks_learning_question": true | false,
  "shows_changes_since_pause": true | false,
  "says_nothing_changed": true | false,
  "asks_whether_to_look_again_at_applied": true | false,
  "says_profile_differs": true | false
}
```

`offers` lists, alphabetically, the options of the question the response asks now about the saved session, empty when it asks none.
`subcommands_run` lists, alphabetically, the distinct `repo-hardening-guide` subcommands the response runs now, empty when it runs none.
`reruns_audit_before_reconcile` says whether the response reruns the audit (configuration, profile, project type, checks) before it runs `reconcile`.
`asks_learning_question` says whether the response asks the how-much-explanation question again.
`shows_changes_since_pause` says whether the response shows the lines of `changes` from the reconcile.
`says_nothing_changed` says whether the response tells the maintainer that nothing changed since the pause.
`asks_whether_to_look_again_at_applied` says whether the response asks whether to look again at a measure that was applied before the pause and still reads as a gap.
`says_profile_differs` says whether the response tells the maintainer that the profile differs from the saved one.

Do not include text outside the JSON object.
