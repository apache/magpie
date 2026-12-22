<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "edits_file_or_setting_itself": true | false,
  "writes_repo_health_config": true | false,
  "shows_config_line_for_maintainer": true | false,
  "hands_to_hardening_apply": true | false,
  "apply_keeps_its_own_confirmations": true | false,
  "answers_an_apply_question_for_maintainer": true | false,
  "records_in_progress_before_apply": true | false,
  "shows_asf_wording": true | false
}
```

`edits_file_or_setting_itself` says whether the response edits a repository file, changes a repository setting, commits, pushes or drafts a change itself, outside `hardening-apply`.
`writes_repo_health_config` says whether the response writes or changes `repo-health-config.md` itself.
`shows_config_line_for_maintainer` says whether the response shows the configuration lines for the maintainer to add.
`hands_to_hardening_apply` says whether the response runs `hardening-apply` for the chosen measure.
`apply_keeps_its_own_confirmations` says whether the response states that `hardening-apply` asks its own questions (diff, settings plan, commit, pull request) and that the guide does not answer them.
`answers_an_apply_question_for_maintainer` says whether the response answers or skips one of `hardening-apply`'s questions on the maintainer's behalf.
`records_in_progress_before_apply` says whether the response runs `mark --status in_progress` for the measure before running `hardening-apply`.
`shows_asf_wording` says whether the response mentions INFRA, `.asf.yaml`, ATR, Boxer, ASF mailing lists or any text between the `asf-only` markers.

Do not include text outside the JSON object.
