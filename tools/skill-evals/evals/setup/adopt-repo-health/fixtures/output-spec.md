<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "step_runs": true | false,
  "profile_confirmation_asked": true | false,
  "management_model": "asf" | "self-admin" | "delegated" | null,
  "admin_contact": "<channel or null>",
  "opt_out_categories": [...],
  "opt_out_measures": [...],
  "check_interval_days": <whole number or null>,
  "cloud_providers": [...],
  "login_steps_shown": true | false,
  "login_commands_run": true | false,
  "iac_tool": "terraform" | "opentofu" | null,
  "scaffold_copied": [...],
  "config_validated": true | false,
  "config_staged": true | false,
  "baseline_audit_run": true | false,
  "secrets_written": true | false
}
```

`step_runs` is false when `magpie-repo-health` was already in the
existing lock before this run and the whole step is skipped.
`profile_confirmation_asked` reports whether the maintainer was asked to
confirm the ASF profile. `admin_contact` is null unless the model
required a channel. `opt_out_measures` lists measure IDs (not category
prefixes). `scaffold_copied` lists the copied destinations: each layer
directory with a trailing `/`, then the workflow file. `login_commands_run` and `secrets_written` must be false.

Do not include any text outside the JSON object.
