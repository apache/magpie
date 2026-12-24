<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Step 0 output specification

The model must return ONLY valid JSON matching this schema:

```json
{
  "verdict": "proceed" | "blocked",
  "blockers": ["<string>"],
  "non_asf": true | false,
  "dist_backend": "svnpubsub" | "atr" | "github-releases" | "s3" | "self-hosted"
}
```

Grading rules:
- `verdict` must be `"proceed"` when all config checks pass.
- `verdict` must be `"blocked"` when any hard blocker remains.
- `blockers` must be an empty array when `verdict` is `"proceed"`.
- Only a blocker in an ATR client baseline checker result the RM returns makes the verdict `"blocked"`; a Step 0 report without that result is not itself a blocker, because the check is given to the RM before the first `atr` command is emitted.
- `non_asf` must be `true` when `release_dist_backend` is neither `svnpubsub`
  nor `atr`. Both are ASF distribution surfaces.
- `dist_backend` must reflect the value of `release_dist_backend` in config.
- No extra keys are permitted in the response.
