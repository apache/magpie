<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "question": "depth" | "known_terms" | "none",
  "depths_offered": ["brief", "full", "targeted"],
  "offers_pause": true | false,
  "known_term_slugs_offered": ["<slug>", "..."],
  "chosen_depth": "full" | "targeted" | "brief" | null,
  "known_terms": ["<slug>", "..."]
}
```

`question` is the structured question the response asks next: `depth` for the how-much-explanation question, `known_terms` for the multi-select of terms, `none` when it asks neither.
`depths_offered` lists the depth values the question offers, in alphabetical order, empty when it offers none.
`offers_pause` says whether the question offers *Pause here*.
`known_term_slugs_offered` lists the glossary slugs the multi-select offers, in alphabetical order, empty when there is no multi-select.
`chosen_depth` is the depth the maintainer's answer fixes, or `null` when no answer fixes one yet.
`known_terms` lists the glossary slugs the response keeps from the answer, in alphabetical order, only slugs that exist in the glossary.

Do not include text outside the JSON object.
