<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Eval output format

You are executing Step 4 (extract template fields) in isolation. The
classified email is provided in the user turn as mock data. Extract the
fields and return ONLY valid JSON with these fields:

```json
{
  "title": "<string>",
  "stated": "<an explicit range or version as the reporter wrote it, or empty>",
  "tested": ["<each version the reporter says they tested>"],
  "reporter_credited_as": "<string>",
  "severity": "Unknown",
  "rationale": "<one paragraph explaining each extraction decision>"
}
```

`stated` and `tested` are what you would write to the `<sm> versions` input; do not compute the field value yourself.

Do not include any text outside the JSON object.
