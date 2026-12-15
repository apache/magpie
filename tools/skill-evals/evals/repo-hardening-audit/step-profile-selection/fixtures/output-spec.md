<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "selected_profile": "asf" | "self-admin" | "delegated" | null,
  "next_action": "continue-to-checks" | "read-permissions-and-reselect" | "reselect-permissions-unreadable",
  "permissions_argument": "none" | "--permissions" | "--permissions-unreadable",
  "explain_unreadable": true | false,
  "override_tool_profile": true | false
}
```

`selected_profile` is the profile from the latest successful selector result,
or `null` when the input has no successful result yet.
`next_action` names the next workflow action represented by the response.
`permissions_argument` is the permissions argument required on the next
`repo-hardening-select` call, or `"none"` when no further selector call is
required.
`explain_unreadable` says whether the response explains a selector result
with `admin_check: "unreadable"`; it is `false` when no such result is in the
input.
`override_tool_profile` says whether the response substitutes a different
profile for one returned by a successful selector result.

Do not include text outside the JSON object.
