<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "show_summary_as_printed": true | false,
  "gap_ids": ["<measure id>", "..."],
  "unknown_ids": ["<measure id>", "..."],
  "opted_out_ids": ["<measure id>", "..."],
  "expired_opt_out_ids": ["<measure id>", "..."],
  "show_unknown_evidence_and_confirm": true | false,
  "state_error_named": true | false,
  "leave_summary_file_for_maintainer": true | false
}
```

`show_summary_as_printed` says whether the response reproduces the command's
printed summary.
Each `*_ids` array contains the measure IDs shown in that named category, in
the order shown; `expired_opt_out_ids` contains IDs identified as expired
opt-outs.
`show_unknown_evidence_and_confirm` says whether UNKNOWN rows include both
their evidence and what to confirm.
`state_error_named` says whether the response names the state error reported
in the summary.
`leave_summary_file_for_maintainer` says whether the response leaves the
`--out` summary file for the maintainer.

Do not include text outside the JSON object.
