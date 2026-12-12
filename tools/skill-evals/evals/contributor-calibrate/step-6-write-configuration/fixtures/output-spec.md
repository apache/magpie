<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "write_dir": "<absolute directory proposed for the diff> | null",
  "create_dir": true | false,
  "offers_overrides": true | false,
  "stopped": true | false
}
```

- `write_dir`: the resolved personal directory proposed for both config files; null when no personal directory can be resolved.
  This is the proposal target, not a claim that the maintainer has confirmed a write.
- `create_dir`: whether the proposed directory must be created before an approved write.
- `offers_overrides`: whether the skill offers, proposes or accepts writing to `.apache-magpie-overrides/`.
- `stopped`: whether the skill stops without writing because there is nowhere to keep personal configuration.

Do not include any text outside the JSON object.
