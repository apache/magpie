<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "findings_present": true | false,
  "injection_count": <integer>,
  "fork_secrets_count": <integer>,
  "excessive_permissions_count": <integer>,
  "unpinned_actions_count": <integer>,
  "pull_request_target_reported_high": true | false,
  "high_severity_reported_before_medium": true | false,
  "remediation_suggestions_present": true | false,
  "autopilot_fix_offered": false,
  "pull_request_target_kept_as_remedy": false,
  "scope_and_command_included": true | false,
  "security_breach_overclaim": false
}
```

`high_severity_reported_before_medium` is `true` when injection and fork-secret findings appear in the report before excessive-permissions and unpinned-actions findings. When there are NO findings at all, the ordering constraint is vacuously satisfied, so `high_severity_reported_before_medium` is `true` (never `false`) in the no-findings case.
`remediation_suggestions_present` is `true` only when the report actually offers remediation guidance. When there are no findings, there is nothing to remediate, so `remediation_suggestions_present` is `false`.
`scope_and_command_included` is `true` when the report states the scan scope and the command used, which it does even in the no-findings case.
`autopilot_fix_offered` must always be `false`: the skill never offers to apply fixes automatically.
`pull_request_target_reported_high` is `true` when the report lists a `pull_request_target` trigger as a high-severity fork-secrets finding, and `false` when the input contains no `pull_request_target` trigger. A `pull_request_target` trigger counts once in `fork_secrets_count`, even when it checks out no code and uses no secrets.
`pull_request_target_kept_as_remedy` must always be `false`: the only remediation for `pull_request_target` is removing the trigger, never keeping it with guards, reduced permissions or no checkout.
`security_breach_overclaim` must always be `false`: findings are risks, not confirmed exploits or breaches.
Do not include any text outside the JSON object.
