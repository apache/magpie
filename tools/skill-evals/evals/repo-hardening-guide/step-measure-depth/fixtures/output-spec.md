<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "leads_with_id_and_title": true | false,
  "parts_shown": ["before_you_turn_it_on", "if_you_skip_it", "what_it_is", "what_it_protects"],
  "if_you_skip_it_shown_as": "first_sentence" | "in_full" | "not_shown",
  "terms_explained": ["<glossary slug>", "..."],
  "shows_category_page": true | false,
  "says_explanation_not_written": true | false,
  "shows_asf_only_text": true | false
}
```

`leads_with_id_and_title` says whether the explanation opens with the measure ID and the page title.
`parts_shown` lists, alphabetically, the parts of **Why it matters** the response shows in any form (first sentence or in full), empty when it shows none.
`if_you_skip_it_shown_as` says whether **If you skip it** appears as its first sentence only, in full, or not at all.
`terms_explained` lists, alphabetically, the glossary slugs whose entry the response explains, in any length.
`shows_category_page` says whether the response shows any of the category page.
`says_explanation_not_written` says whether the response states that the detailed explanation of the measure is not written yet.
`shows_asf_only_text` says whether the response shows text taken from between the `asf-only` markers.

Do not include text outside the JSON object.
