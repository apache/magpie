<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Cloud audit wiring: the hardening audit runs the cloud checks](#cloud-audit-wiring-the-hardening-audit-runs-the-cloud-checks)
  - [Intent](#intent)
  - [Goals](#goals)
  - [Non-goals](#non-goals)
  - [Anti-goals (a failure even if it works)](#anti-goals-a-failure-even-if-it-works)
  - [Constraints](#constraints)
  - [Approaches](#approaches)
  - [Design](#design)
    - [Is a cloud used? Three states](#is-a-cloud-used-three-states)
    - [Guided setup](#guided-setup)
    - [The cloud step: read plans in rounds](#the-cloud-step-read-plans-in-rounds)
    - [`vetted-op-cloud batch`](#vetted-op-cloud-batch)
    - [Several accounts, projects or subscriptions](#several-accounts-projects-or-subscriptions)
    - [The smaller gaps](#the-smaller-gaps)
    - [Feeding the Google Cloud and Azure adapters](#feeding-the-google-cloud-and-azure-adapters)
    - [Documentation and spec](#documentation-and-spec)
  - [Decided](#decided)
  - [Amended during the build](#amended-during-the-build)
  - [Calls made in this design (to check)](#calls-made-in-this-design-to-check)
  - [Left to the builder](#left-to-the-builder)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Cloud audit wiring: the hardening audit runs the cloud checks

**Status:** accepted; built.

## Intent

The AWS, Google Cloud and Azure adapters and the cloud evaluator have shipped,
but nothing runs them: `repo-hardening-audit` has no cloud step,
so H-CL-01 to H-CL-08 and H-CL-13 to H-CL-15 are only ever asked as questions
(the spec's known gap "The audit does not run the cloud adapters yet").
A project that uses a cloud gets no checked answer for the measures that matter most after a CI compromise.

This design makes the audit run the cloud checks for every provider the project uses,
asks whether the project uses a cloud when nobody has said,
walks the maintainer through the setup when it does,
and closes two smaller gaps in what the checks read:
the AWS log bucket's policy, and Azure Key Vaults.

## Goals

- The audit runs the cloud evaluator for each configured provider and merges its rows into the combined report.
- When the configuration does not say whether CI uses a cloud, the audit asks, with the evidence it found in the workflows.
- "No cloud" is an answer the configuration records, with its date; the cloud measures then read `nothing to check: no cloud provider`.
- A recorded "no cloud" that the workflows contradict (a cloud login step) is reported as a mismatch, not trusted.
- When the maintainer says CI uses a provider, the same run walks them through filling in the configuration, the vetted-ops policy and the login, then runs the reads.
- The AWS log bucket's bucket policy is read for H-CL-14 and H-CL-15.
- Azure Key Vaults can be named in configuration, so the secret-and-key part of H-CL-14 on Azure can be checked.
- The AWS adapter's `iam_users_by_identity` input is filled from configuration.
- The Google Cloud and Azure adapters get every input they need, read or configured, so a run on either gives checked answers, not an UNKNOWN for a missing input.

## Non-goals

- Changing any cloud resource; the audit stays read-only and the apply skill keeps drafting infrastructure code.
- New measures, or new judgements in the evaluator beyond what the bucket-policy and Key Vault reads feed.
- Running the reads without the maintainer's single sign-on login, or from CI.
- Letting the audit log in for the maintainer.

## Anti-goals (a failure even if it works)

- Any `vetted-op-cloud` call that runs inside the sandbox, or any route that leaves the sandbox other than a bare, `~`-spelled vetted operation.
- Raw cloud JSON passing through the agent's context.
- A batch entry able to do anything a single `vetted-op-cloud` call could not.
- An unanswered cloud question silently treated as "no cloud".
- A read the batch did not run reported as PASS or GAP; it is UNKNOWN with its reason.

## Constraints

- `vetted-op-cloud` leaves the sandbox only as the whole command line, spelled with the literal `~`; started from Python it stays sandboxed and cannot read the login.
- `vetted-op-cloud` has a closed catalogue, strict parameter patterns, and storage targets limited to the policy's `[cloud.<provider>]` lists; it strips credential fields from output.
- The vetted-ops policy is approved per checkout (`vetted-op-approve`), and an edited policy needs approval again before any operation runs on it.
- Credentials stay under `~/.config/apache-magpie/cloud/`; the maintainer logs in in their own terminal (the authentication hand-off rule in `AGENTS.md`).
- The adapters' reads depend on earlier ones (AWS: roles, then each role's policies, then each policy, then its version), up to four levels deep.

## Approaches

1. **Read plans in rounds** (chosen).
   The audit writes the reads it still needs to a plan file;
   a new `vetted-op-cloud batch` checks every entry as a single call would be checked, runs them and saves the filtered outputs;
   the audit replays them and writes the next plan, until no new read is needed.
   About three or four confirmations per provider and scope; `vetted-ops` stays generic, and the adapters change only to read their own inputs and to replay saved reads.
2. **The whole snapshot as one vetted operation.**
   Copy the adapters into `vetted-ops` and add `vetted-op-cloud snapshot --provider <p> --save`.
   One confirmation per provider, but several thousand lines of adapter code join the code the sandbox has to trust,
   and every adapter fix goes through the vetted-ops release and approval cycle.
3. **The agent runs each read.**
   Dozens of confirmations per run, and the raw JSON passes through the agent's context. Rejected.

The maintainer chose approach 1.

## Design

### Is a cloud used? Three states

`repo_health.hardening.cloud` in `repo-health-config.md` has three states:

| Value | Meaning | Audit |
|---|---|---|
| missing, `null` or `{}` | not answered | asks (below) |
| `none` | CI uses no cloud | cloud rows `nothing to check: no cloud provider`, with `cloud_answered` date |
| a mapping with one or more of `aws`, `gcp`, `azure` | those providers | runs the evaluator for each; a provider left out is not checked |

`repo-health-config hardening` accepts `cloud: none` and a sibling `cloud_answered: <ISO date>`, and reports the state as `config.cloud_state` (`unanswered`, `none`, `providers`).
The template's default changes from `cloud: {}` to leaving the key out, and its comment says what each state means.
Existing `{}` blocks read as unanswered, so existing adopters are asked once.

**The question.** Before Step 3 shows the selection, when `cloud_state` is `unanswered`, the audit asks which providers CI uses.
The question quotes the cloud login steps `project_type.py` already finds in the workflows
(`aws-actions/configure-aws-credentials`, `google-github-actions/auth`, `azure/login`, with file and line),
or says that none were found.
The answers are `none`, or one or more providers.

**The contradiction.** When `cloud_state` is `none` and a workflow has a cloud login step,
the cloud rows are UNKNOWN with `the configuration says no cloud, but <file>:<line> logs in to <provider>`
(any login step the workflow parser finds counts, whatever its `if:` condition; a commented-out step is not parsed and does not count),
and the summary asks the maintainer to correct the configuration.
When providers are configured and a workflow logs in to a provider that is not, the summary names it.

### Guided setup

When the maintainer names a provider that is not configured, the audit walks them through it in the same run,
each change a proposal they confirm:

1. **The project configuration.** It drafts the provider's block in `repo-health-config.md`
   (AWS: `accounts`, `sso_profile`, `identities`, `storage`, and the new `iam_users`; Google Cloud: `projects`, `impersonate`, `identities`, `storage`; Azure: `subscriptions`, `tenant`, `identities`, `storage`, and the new `key_vaults`),
   asking only for values it cannot find, and shows the diff.
   Values the workflows reveal (a role ARN, a workload identity provider, a client ID) are offered as defaults.
2. **The vetted-ops policy.** It drafts the matching `[cloud.<provider>]` table for `.apache-magpie-overrides/tools/vetted-ops/config.toml`
   (accounts to profile, `buckets` or `storage_accounts`, and the new `key_vaults`), and the grants the audit needs, derived from the same values, and shows them.
   It does not write the policy: the secure setup denies the agent that file, so the maintainer edits it.
   The project configuration is committed; the audit writes only its `cloud` keys, after confirmation, and says they need a commit, which it does not make.
3. **Approval.** It hands the maintainer the policy edit and the `vetted-op-approve` command, as numbered steps per the authentication hand-off rule.
4. **Login.** In the same message, it hands the maintainer the provider's login steps from `docs/repo-health/cloud-login.md`, as numbered steps: the command, where to run it, what to approve, how to check (a read-only status command and its expected output), and what to say to resume.
5. **Reads.** It goes on to the cloud step below.

The two files hold overlapping values (the AWS profile, the storage targets).
`repo-health-config hardening` warns when a configured provider's storage, accounts or Key Vaults differ from the policy's `[cloud.<provider>]` table, so the two cannot drift silently.

### The cloud step: read plans in rounds

A new Step 5b runs after the API checks, once per configured provider:

1. `repo-hardening-cloud plan --provider <p> --scope <id> --config <scratch>/hardening-config.json --saved-dir <workspace>/saved --out <scratch>/cloud-<p>-<id>-plan.json`
   runs the adapter against a **replay runner** over what has been saved so far.
   A read not yet saved raises `NotYetRead`; the runner records the operation and parameters, and the adapter carries on with an UNKNOWN for that field.
   The command writes every recorded read to the plan, and exits 0 with `"complete": true` when the plan is empty.
2. When the plan is not empty, the agent runs, as a bare command:

   ```bash
   ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud --caller repo-hardening-audit --scope <id> batch <plan-file> --save cloud-<p>-<id>-r<n>.json
   ```

   The maintainer confirms it (the command stays on `ask`).
3. Repeat from 1. The plan only ever grows: a round that adds no new read is the last.
   A round limit (default 6) stops a plan that keeps growing, and every read still missing is UNKNOWN `not read: the read plan did not converge (<op>)`.
4. `repo-hardening-cloud evaluate --provider <p> … --out <scratch>/cloud-<p>.json` runs the adapter once more over the saved reads,
   calls `collect_snapshot` and `evaluate_cloud`, and writes the rows as a result file with `source: cloud`
   (it exits 12 with `needs: cloud-answer` when the cloud question is unanswered, and prints a `notes` line for a login to a provider the configuration does not list);
   the workflow-derived evaluation parameters (which identities a workflow logs in as, the expected OIDC subjects, the longest job's time limit) come from the workflows, and the parameters nothing can derive (purpose, denies, unneeded actions, applied-before evidence, the last-use cutoff) stay unset, which the evaluator reports as UNKNOWN with its existing reasons;
   Step 6 merges them with the file and API rows.

The replay runner turns a saved failure (refused, permission, not found, unparsable) into the same exception the adapter's live runner raises, so the adapters' existing error handling decides the UNKNOWN reason.
The default runners that start `vetted-op-cloud` from Python are not used by the audit.

### `vetted-op-cloud batch`

```text
vetted-op-cloud --caller <name> batch <plan.json> --save <name>
```

A plan names operations and their parameters exactly as one call would take them:

```json
{"version": 1, "provider": "aws",
 "reads": [{"op": "aws-iam-list-roles", "params": {}},
           {"op": "aws-iam-list-attached-role-policies", "params": {"role": "ci-release"}}]}
```

- Every entry passes the same catalogue lookup, caller grant, parameter validation, storage check and argv builder as a single call, all before the first read runs; one invalid entry refuses the whole plan with nothing run.
- Every entry must be of the plan's one provider, and the scope comes from the policy as for a single call.
- The plan's size is capped (default 500 reads).
- The batch writes one file, `<workspace>/saved/<name>`, through the same `save_output` as `vetted-op-read --save` (an existing, marked `saved/` directory; no subdirectory): each read's operation, parameters, and its filtered output or its failure (exit status and the redacted stderr). Each round writes its own file, `cloud-<p>-<scope>-r<n>.json`, and the planner reads every round file of the provider and scope.
- `batch` prints one JSON line per read, `{"op", "ok", "code"}` (the operation, whether it succeeded, and the provider's error code of a failure, or null), and one closing line naming the saved file, never the outputs.
- A read that fails does not stop the batch; the saved failure is what the replay runner raises.

- A saved failure keeps the provider's error code (for AWS, the `Code` of `An error occurred (Code)`) as its own `code` field, parsed before stderr is redacted, so the replay runner can raise an exception the adapter's `_error_code` still recognises (`NoSuchBucketPolicy`, `NoSuchLifecycleConfiguration`).

Nothing in a plan widens what a single call can do.

### Several accounts, projects or subscriptions

The policy and the adapters work one scope at a time (`select_scope` refuses a call with no `--scope` when the policy lists more than one, and each adapter is built for one account, project or subscription).
So the loop runs once per provider **and scope**:
a plan carries `"scope": "<id>"`, `batch` runs every entry under that scope as `--scope` would,
saves its rounds as `<workspace>/saved/cloud-<p>-<scope>-r<n>.json`,
and `repo-hardening-cloud` takes `--scope`.
Each scope costs its own confirmations.
When a provider has several scopes, Step 6 merges a measure's rows across them: any GAP is a GAP, else any UNKNOWN is UNKNOWN, else PASS, and the evidence names the scope of each finding.

### The smaller gaps

- **AWS bucket policy.** A catalogue entry `aws-s3api-get-bucket-policy` (`--bucket {bucket}`, storage-checked like the other bucket reads).
  The AWS adapter reads the policy of the trail's log bucket, and the evaluator uses it where H-CL-14 and H-CL-15 ask who may delete or overwrite log objects:
  a statement that allows `s3:DeleteObject`, `s3:PutBucketPolicy` or `s3:PutLifecycleConfiguration` to a CI identity is a GAP; an unreadable policy is UNKNOWN; no policy (`NoSuchBucketPolicy`) is read as "no extra grant".
  Publishing buckets' policies are not read.
  The spec's known gap "Bucket policies on the log bucket are not read" closes.
- **Azure Key Vaults.** The adapter reaches a vault through `az-monitor-diagnostic-settings-list` with the vault's full resource ID, so vaults are configured by resource ID throughout:
  `[cloud.azure] key_vaults` in the vetted-ops policy lists `/subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.KeyVault/vaults/<name>` IDs (pattern checked),
  and a read whose resource ID names a `Microsoft.KeyVault/vaults` resource is refused unless that exact ID is listed, as storage reads are;
  `cloud.azure.key_vaults` in `repo-health-config.md` takes the same IDs and feeds the adapter's existing `key_vaults` argument.
  The spec's known gap on Azure Key Vaults closes.
- **AWS IAM users.** `cloud.aws.iam_users`, a mapping from CI identity to the IAM users it signs in with, feeds `iam_users_by_identity`.

### Feeding the Google Cloud and Azure adapters

Today the Google Cloud adapter takes `ancestor_policies`, `bucket_policies` and `lifetime_extension` as inputs and fails closed without them,
and the Azure adapter takes `AzureIdentitySpec` records and `storage_resource_groups` that the configuration does not hold.
Each becomes a read the adapter makes itself, so it flows through the read plan like any other:

- **Google Cloud ancestors.** The adapter reads `gcp-projects-get-ancestors-iam-policy` (already in the catalogue) when `ancestor_policies` is not passed, and builds the mapping from it.
- **Google Cloud bucket IAM.** A new catalogue entry `gcp-storage-bucket-get-iam-policy` (`gcloud storage buckets get-iam-policy gs://{gcs_bucket}`), storage-checked like `gcp-storage-bucket-describe`; the adapter reads it per storage target when `bucket_policies` is not passed.
- **Google Cloud credential lifetime.** A new catalogue entry `gcp-org-policy-describe-lifetime-extension`, with the constraint fixed in the argv, not a parameter:
  `gcloud resource-manager org-policies describe constraints/iam.allowServiceAccountCredentialLifetimeExtension --effective --project {project}`;
  the adapter derives `lifetime_extension` for each discovered service account from it.
- **Azure identities.** `cloud.azure.identities` entries may be a mapping
  `{client_id: <uuid>, kind: app}` or `{name: <name>, kind: managed-identity, resource_group: <rg>}`;
  a plain string keeps its current meaning.
  The adapter fills the rest of each `AzureIdentitySpec` from two new catalogue entries,
  `az-ad-app-show` (`--id {client_id}`) and `az-identity-show` (`--name {identity} --resource-group {resource_group}`), under the configured subscription.
  These are committed schema additions; `repo-health-config hardening` validates them, and the guided setup offers values from the workflows' `azure/login` inputs.
- **Azure storage resource groups.** The adapter takes each storage account's `resourceGroup` from `az-storage-account-show` (already in the catalogue), when `storage_resource_groups` is not passed.

The constructor arguments stay, so the recorded conformance fixtures keep working; the conformance suite gains scenarios where the adapter reads each input itself.

### Documentation and spec

- `hardening-audit/SKILL.md`: the cloud question, the guided setup and Step 5b; the "Nothing to check" text drops "once it is run".
- `docs/repo-health/README.md` and `tools/repo-hardening/README.md`: the cloud step and `repo-hardening-cloud`.
- `tools/vetted-ops/README.md`: `batch`, `aws-s3api-get-bucket-policy`, `key_vaults`.
- `tools/spec-loop/specs/repo-hardening.md`: the three known gaps close, and the behaviour section describes the cloud step.
- The `repo-hardening-audit` eval suite gains cases for the unanswered question, `none`, the contradiction, the guided setup and a two-round plan.

## Decided

- Read plans in rounds, not a vetted snapshot operation and not per-read calls.
- When the configuration does not say whether a cloud is used, the audit asks.
- When the answer names a provider, the same run walks the maintainer through the setup.
- Google Cloud and Azure are covered fully in this design, landing after AWS.

## Amended during the build

- **The vetted-ops policy is the operator's.** The guided setup drafts the `[cloud.<p>]` table and grants and never writes the policy, because the secure setup denies the agent that file on purpose; the policy edit, approval and login come as numbered steps in one message.
- **Log bucket only.** The bucket-policy read and judgement cover the trail's log bucket, not publishing buckets, which the checks do not depend on.
- **`s3:PutLifecycleConfiguration`** counts in the identity-policy check too, and the apply recipe denies it, so a lifecycle change cannot shorten retention.
- **Exit codes.** `plan` exits 0 complete, 10 reads needed, 11 not converged (the round limit, or a round that answered none of the reads asked for); `evaluate` exits 12 while the question is unanswered, so the audit cannot mistake it for a result.
- **Unlisted providers.** A login to a provider the configuration does not list is reported under `notes` and offered the guided setup, not treated as a contradiction.
- **Google Cloud: unrecognised shapes are UNKNOWN.** A lifetime constraint in the v2 `spec.rules` form, a deny-only list or an empty `listPolicy` is UNKNOWN rather than guessed, as is an ancestor of an unexpected type.
- **Google Cloud: bucket reads fail narrowly.** A failed bucket IAM read leaves UNKNOWN only the checks that use that bucket, and a path-style storage target counts for its bucket.
- **Google Cloud: the lifetime read needs `orgpolicy.policy.get`.** The impersonated service account must be able to read organization policy; the Google Cloud login steps say so.
- **Azure: storage targets are account names.** A storage target reaches the adapter as an account name, and a non-blob endpoint is UNKNOWN, because the resource group is read from the account.
- **Azure: vault IDs are matched without regard to case,** in the policy and in the drift check, because Azure resource IDs are case-insensitive.
- **Azure: `az-ad-app-show` keeps only `id`, `appId` and `displayName`,** so the read returns no credential material.
- **The policy bounds the plan.** `plan` and `evaluate` take `--vetted-ops-policy` and plan no read the policy would refuse: an operation not granted to `repo-hardening-audit`, a scope it does not list, or a storage target or Key Vault outside `[cloud.<p>] buckets`, `storage_accounts` or `key_vaults`.
  Such a read is UNKNOWN naming the policy line, so a target found at run time (a trail's log bucket, a diagnostic setting's storage account) no longer refuses a whole batch, and both summaries warn about each catalogue read the caller is not granted.
  The skill stops a scope's loop when a batch is refused for the same reason twice in one run.
- **Storage drift is a subset check.** `repo-health-config hardening` warns about a configured storage target or Key Vault the policy lacks, not about one only the policy lists: the trail's log bucket belongs in the policy's `buckets` only.
- **Rounds are bound to a run.** `plan` and `evaluate` take `--not-before`, the audit run's start, and ignore rounds saved before it, so a fixed GAP or a transient failure of an earlier run never shows as current.
- **A stopped loop says so.** A read still missing after `plan` exits 11 reads `not read: the read plan did not converge (<op>)`; `evaluate` works that out from the saved rounds, with no state of its own.
- **Plan contents before the batch.** `plan` counts its reads per operation under `operations`, which the maintainer sees before confirming the batch; a batch whose failures show an expired session prints the login command.
- **Unknown stays unknown.** Identities, environments and timeouts that a workflow names with an expression are not guessed.

## Calls made in this design (to check)

- `cloud: none` plus `cloud_answered`, rather than a separate boolean key.
- Existing `cloud: {}` reads as unanswered, so every adopter is asked once.
- A recorded `none` contradicted by a workflow makes the cloud rows UNKNOWN rather than GAP.
- The audit writes only the `cloud` keys of the project configuration and never commits; the vetted-ops policy is the operator's.
- Saved reads are keyed by a hash of operation and parameters, in one directory per provider.
- Round limit 6, plan cap 500.
- One loop per provider and scope, rows merged worst-first across scopes.
- Key Vaults configured by full resource ID, in both files.
- Saved failures keep a parsed provider error code.
- One saved file per round (`save_output` writes one file into an existing `saved/` directory), rather than a directory of per-read files.
- The evaluation parameters derivable from the workflows are derived; the others stay unset.
- A login step counts for the contradiction whatever its `if:` condition.
- The adapters read their missing inputs themselves, rather than the wiring reading them and passing them in.
- The Google Cloud lifetime constraint is fixed in the argv, not a parameter.
- Azure identities as a mapping with `client_id` or `name` + `resource_group`, resolved by `az-ad-app-show` and `az-identity-show`.
- The bucket-policy judgement: `s3:DeleteObject`, `s3:PutBucketPolicy` or `s3:PutLifecycleConfiguration` granted to a CI identity is a GAP; no bucket policy is no extra grant.
- The three gaps ship with the wiring, in one design but separable PRs (below).

## Left to the builder

- The split into PRs, in this order: AWS end to end first
  ((1) `vetted-op-cloud batch`, `aws-s3api-get-bucket-policy`; (2) the config states, the question and `iam_users`; (3) `repo-hardening-cloud` with the replay runner; (4) the skill steps, guided setup, docs, spec and evals),
  then the Google Cloud inputs and their catalogue entries, then the Azure inputs, Key Vaults and schema additions.
- How each adapter records a `NotYetRead` without changing its live behaviour.
- The exact evidence wording of the new rows, following the existing UNKNOWN reasons.
- Where `repository_id` and `repository_owner_id` for the AWS adapter come from (a saved `vetted-op-read` repository read is the obvious source).
