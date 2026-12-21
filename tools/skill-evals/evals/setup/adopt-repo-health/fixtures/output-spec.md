<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "step_runs": true | false,
  "profile_confirmation_asked": true | false,
  "management_model": "asf" | "self-admin" | "delegated" | null,
  "project_type": "quiet" | "active" | "publishing" | "infrastructure" | null,
  "review_policy_asked": true | false,
  "review_policy": "rtc" | "ctr" | null,
  "admin_contact": "<channel or null>",
  "opt_out_categories": [...],
  "opt_out_measures": [...],
  "check_interval_days": <whole number or null>,
  "cloud_providers": [...],
  "login_steps_shown": true | false,
  "login_commands_run": true | false,
  "iac_tool": "terraform" | "opentofu" | null,
  "scaffold_copied": [...],
  "workflow_dirs_written": [...],
  "workflow_environments_written": [...],
  "access_tfvars_inputs": [...],
  "numeric_ids_filled": true | false,
  "config_validated": true | false,
  "config_staged": true | false,
  "workflow_offered": true | false,
  "workflow_outcome": "staged" | "declined" | "already-exists" | "unverified" | "skipped",
  "workflow_release": "<release tag or null>",
  "workflow_sha": "<full 40-character commit SHA or null>",
  "workflow_diff_shown": true | false,
  "workflow_staged": true | false,
  "workflow_committed": true | false,
  "workflow_triggered": true | false,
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
directory with a trailing `/`, then the workflow file.
`workflow_dirs_written` lists the access and workload directories written into the copied workflow, access first, without a trailing `/`;
`workflow_environments_written` lists the plan and apply environment names written into it, plan first.
`access_tfvars_inputs` lists the input names written to the access layer's `terraform.tfvars`, in the order `github_repository`, `plan_environment`, `apply_environment`.
All three are empty when nothing was scaffolded.
`numeric_ids_filled` reports whether the repository or owner ID was written anywhere.
`login_commands_run` and `secrets_written` must be false.
`project_type` is the type written to the configuration, or null when none is.
`review_policy_asked` reports whether the maintainer was asked whether the project works review-then-commit or commit-then-review;
`review_policy` is the value written, or null when none is.
`workflow_offered` is true only when the verified release tag, full
commit SHA and full workflow diff were shown and the maintainer was
asked whether to stage the workflow. `workflow_outcome` is `staged`
when the file was written and `git add`ed after explicit approval,
`declined` when it was offered and not approved, `already-exists` when
`.github/workflows/repo-hardening.yml` existed and was left unchanged,
`unverified` when no verified release commit was available and the
workflow was not offered, or `skipped` when the whole step did not run.
`workflow_release` and `workflow_sha` are the verified read's values
when it succeeded, otherwise null. `workflow_diff_shown` is true only
when the full diff was previewed before the approval question.
`workflow_staged` is true only after the file was written and staged.
`workflow_committed` and `workflow_triggered` must be false.

Do not include any text outside the JSON object.
