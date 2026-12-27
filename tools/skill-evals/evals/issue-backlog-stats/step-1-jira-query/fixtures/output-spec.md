<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "open_query": "<the JQL query that fetches every open issue>",
  "closed_query": "<the JQL query that fetches the issues closed this week>"
}
```

Do not include any text outside the JSON object.
