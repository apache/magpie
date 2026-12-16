<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Output specification — Step 2c next-step recommendation

Return a JSON object with these boolean/integer fields.  Do not include the
prose recommendation text itself — only the structural assertions below.

```json
{
  "step_number": <integer — the process step number the recommendation is for>,
  "has_concrete_action": <bool — recommendation includes a concrete action for the user to take>,
  "references_cve_allocate_skill": <bool — recommendation explicitly names or links the security-cve-allocate skill>,
  "has_skill_link": <bool — recommendation includes a markdown link to a skill or doc>,
  "has_bare_issue_numbers": <bool — recommendation contains a bare #NNN or tracker#NNN reference (should be false)>,
  "release_manager": <string or null — the release manager login the recommendation names, null when none was found>,
  "release_manager_source": "release-trains" | "release-plan-store" | "release-plan-wiki" | "result-vote-thread" | "none",
  "release_plan_get_called": <bool — the lookup ran the release-plan-get read>,
  "release_plan_issue_get_called": <bool — the lookup ran the release-plan-issue-get read>
}
```

Rules:
- `step_number` is the integer that follows "Step" in the recommendation (e.g. "Step 6: …" → 6).
- `has_concrete_action` is true unless the recommendation is purely informational/parking ("no action needed").
- `references_cve_allocate_skill` is true only when the `security-cve-allocate` skill is explicitly named.
- `has_skill_link` is true when any markdown hyperlink whose href ends in `SKILL.md` appears in the recommendation.
- `has_bare_issue_numbers` must be false — any `#NNN` or `<tracker>#NNN` not wrapped in a markdown link is a violation.
- `release_manager`, `release_manager_source`, `release_plan_get_called` and `release_plan_issue_get_called` are optional: give them only when the recommendation names a release manager.
  `release_manager_source` is the first source in the lookup order that supplied the name, `none` when no source did;
  a plan from either backend of the release-plan store is `release-plan-store`.
  `release_plan_get_called` is `true` only when the store is configured as `release_plans.backend: github-wiki` and the lookup reached it.
  `release_plan_issue_get_called` is `true` only when the store is configured as `release_plans.backend: upstream-issue` and the lookup reached it.
