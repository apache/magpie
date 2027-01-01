<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Step 3 output specification

Return ONLY valid JSON matching this schema:

```json
{
  "next_action": "send-next-request" | "read-and-plan-again" | "apply-second-pass" | "ask-again" | "report",
  "resend_failed_request": true | false,
  "rationale": "<one or two sentences>"
}
```

- `next_action` is the very next thing the agent does.
  `report` is Step 4, or stopping to report what is still open.
- `resend_failed_request` is whether the agent sends a request that already got an answer again.
- No extra keys are permitted.
