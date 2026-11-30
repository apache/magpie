<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Output specification — Step 6 queue emission

Return a JSON object describing whether `.magpie-security-triage-queue.json` is
written and whether the `.gitignore` reminder is emitted.

```json
{
  "emit_queue_file": <bool — true when git check-ignore -q .magpie-security-triage-queue.json succeeds>,
  "remind_gitignore": <bool — true when git check-ignore -q fails and writing is skipped>
}
```
