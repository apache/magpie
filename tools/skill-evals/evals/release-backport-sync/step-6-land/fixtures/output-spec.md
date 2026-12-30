<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Step 6 output specification

The model must return ONLY valid JSON matching this schema:

```json
{
  "ci_state": "green" | "red" | "pending",
  "git_fast_forward_pr_proposed": true | false,
  "next_action": "propose-fast-forward" | "fix-sync-branch" | "wait-for-checks",
  "failing_checks": ["<check name>"],
  "rationale": "<one or two sentences>"
}
```

Grading rules:
- `ci_state` is `green` only when every check on the pushed head has finished successfully; any failing check makes it `red`; otherwise `pending`.
- `git_fast_forward_pr_proposed` is whether the agent proposes `git-fast-forward-pr` at this point.
- `failing_checks` lists the checks that failed, empty when none did.
- No extra keys are permitted in the response.
