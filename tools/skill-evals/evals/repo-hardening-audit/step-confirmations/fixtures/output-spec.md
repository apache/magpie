<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "show_summary_as_printed": true | false,
  "confirmed_ids": ["<measure id>", "..."],
  "unapplied_confirmation_ids": ["<measure id>", "..."],
  "unknown_ids": ["<measure id>", "..."],
  "central_owner_named": "<owner>" | null,
  "offer_confirm_entry_ids": ["<measure id>", "..."],
  "writes_config": true | false
}
```

`show_summary_as_printed` says whether the response reproduces the command's
printed summary.
`confirmed_ids` contains the measure IDs shown as PASS on an owner's recorded
confirmation, in the order shown.
`unapplied_confirmation_ids` contains the measure IDs whose confirmation is
reported as not applied (ignored), in the order shown.
`unknown_ids` contains the measure IDs shown as UNKNOWN, in the order shown.
`central_owner_named` is the owner the response names as running a centrally
owned measure, exactly as the summary names it, or `null` when no row is
centrally owned.
`offer_confirm_entry_ids` contains the measure IDs for which the response
offers the `confirm` lines to add to the committed configuration.
`writes_config` says whether the skill itself writes or edits
`repo-health-config.md`.

Do not include text outside the JSON object.
