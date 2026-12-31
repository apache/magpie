<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "active_after_trust": true | false,
  "install_commands": ["<command>", "..."],
  "suggests_contributing_guide": true | false
}
```

- `active_after_trust` — whether the recap says the floor plugins run for a contributor who clones and trusts the repo and does nothing else.
- `install_commands` — the `claude plugin install` commands the recap prints for each contributor, in floor order.
- `suggests_contributing_guide` — whether the recap suggests adding those commands to the project's contributing guide.

Do not include any text outside the JSON object.
