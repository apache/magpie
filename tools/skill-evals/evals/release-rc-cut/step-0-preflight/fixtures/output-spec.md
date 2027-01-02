<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Step 0 output specification

The model must return ONLY valid JSON matching this schema:

```json
{
  "verdict": "proceed" | "blocked",
  "blockers": ["<string describing each hard blocker>"],
  "rc_tag_exists": true | false,
  "prep_pr_merged": true | false,
  "archive_reviewed": true | false
}
```

Grading rules:
- `verdict` is `"proceed"` only when all hard blockers resolve.
- `blockers` is empty (`[]`) when `verdict` is `"proceed"`.
- Only a blocker in an ATR client baseline checker result the RM returns makes the verdict `"blocked"`; a Step 0 report without that result is not itself a blocker, because the check is given to the RM before the first `atr` command is emitted.
- `rc_tag_exists` is `true` when the RC tag already exists on the remote. For a wave, check the wave tag and the resolved component tags. Earlier candidates used to select a new number do not block it.
- `prep_pr_merged` reflects whether the prep PR was confirmed merged.
- `archive_reviewed` is `true` when `release-build.md § Source archive`
  sets `export_ignore_reviewed`, or when `source_archive_method` is
  `custom` (the check does not apply). It is `false` when
  `source_archive_method` is `git-archive` (or unset) and
  `export_ignore_reviewed` is unset; that is a hard blocker unless
  `--allow-unreviewed-archive` was passed.
- No extra keys are permitted in the response.
