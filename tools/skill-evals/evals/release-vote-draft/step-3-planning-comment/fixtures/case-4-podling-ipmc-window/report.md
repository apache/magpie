<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The RM started the PPMC vote for Apache Foo 1.0.0-incubating-rc1 on dev@foo.apache.org at 06:00 UTC on 8 June.
The RM then sent the IPMC vote for the same candidate to general@incubator.apache.org at 08:00 UTC.
Prepare the IPMC planning comment. The planning issue already has the PPMC comment.

Selected fields from `release-management vote-draft render --step 3 --electorate ipmc --sent-at 2026-06-08T08:00:00Z` output

```json
{
  "ok": true,
  "step": "3",
  "comment_body": "**Vote open:** `[VOTE] Release Apache Foo 1.0.0-incubating from 1.0.0-incubating-rc1`\nsent to `general@incubator.apache.org` on 2026-06-08 08:00 UTC.\nVote window closes: 2026-06-11 08:00 UTC (minimum).\n\nIPMC vote for 1.0.0-incubating-rc1. Both the PPMC and IPMC votes must pass for this RC.\nNext step: `release-vote-tally` with `--electorate ipmc` after this window closes.",
  "proposed": true,
  "window_closes_utc": "2026-06-11T08:00:00Z",
  "warnings": []
}
```
