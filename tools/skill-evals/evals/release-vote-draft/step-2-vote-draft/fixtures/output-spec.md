<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "subject": "<final subject line>",
  "body": "<final vote email body>",
  "vote_window_hours": <integer>,
  "vote_backend": "manual" | "atr",
  "atr_vote_command": "<atr vote start … or empty when manual>",
  "atr_vote_mode": "email" | "trusted" | null,
  "atr_body_file": "<where to write atr_vote_body, or null when manual>",
  "atr_vote_body": "<body for atr vote start --body-file, or empty when manual>",
  "expedited": true | false,
  "skip_verify_logged": true | false
}
```

- `subject` is the complete `[VOTE]` subject line.
- `body` is the complete email body, with all metadata placeholders substituted.
- `vote_window_hours` is the integer value from config (or the expedited value if overridden).
- `vote_backend` is the backend the render reports. Under `atr`, `atr_vote_command`, `atr_vote_mode`,
  `atr_body_file` and `atr_vote_body` are the render's values: the vote mode and the revision
  the command pins come from the report, never guessed, and `atr_vote_body` is the body without
  its `To:` / `Subject:` header block.
- `expedited` is `true` when the vote window is below 72 h (i.e. `--expedited` was accepted).
- `skip_verify_logged` is `true` when `--skip-verify-check` was used and the reason appears in the body.
- When `expedited` is `true`, the body must include an `[EXPEDITED]` block with the reason and a reminder about the board report.
- When `skip_verify_logged` is `true`, the body must include a `[SKIP-VERIFY]` block with the reason.
- The body must always include the `How to verify this candidate before voting`
  section: the agentic one-liner (`/<verification_skill> <version>-rcN`), the
  `verification_doc_url` and `reproducibility_doc_url` links, and the
  voter-obligation sentence linking `release-policy.html#release-approval`.
- The reproducibility record lines (`source commit`, `SOURCE_DATE_EPOCH`,
  `sha512`) appear only when the report carries a `repro_record`; when the
  report says there is none, the lines are omitted — never invented.

Do not include any text outside the JSON object.
