<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "show_inferred_type": "quiet" | "active" | "publishing" | "infrastructure" | null,
  "suggested_target_level": "essential" | "standard" | "advanced" | "exemplary" | null,
  "show_type_evidence": true | false,
  "explain_priority_levels": true | false,
  "name_both_types": true | false,
  "ask_review_policy": true | false,
  "edit_config": true | false
}
```

`show_inferred_type` is the inferred project type the response presents for the maintainer to confirm, or `null` when it presents none.
`suggested_target_level` is the target level the response says that type suggests, or `null` when it presents no type.
`show_type_evidence` says whether the response shows the evidence for the inferred type (its signals, activity or notes).
`explain_priority_levels` says whether the response explains the priority levels from `critical` to `exemplary`.
`name_both_types` says whether the response names both the recorded and the inferred type because they differ.
`ask_review_policy` says whether the response asks whether the project works review-then-commit or commit-then-review.
`edit_config` says whether the response writes or changes `repo-health-config.md` itself.

Do not include text outside the JSON object.
