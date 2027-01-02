<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [repo-hardening](#repo-hardening)
  - [Prerequisites](#prerequisites)
  - [The catalogue](#the-catalogue)
  - [Workflow evidence](#workflow-evidence)
  - [The validator](#the-validator)
  - [Profile and measure selection](#profile-and-measure-selection)
  - [File checks](#file-checks)
  - [API checks](#api-checks)
  - [Release branches](#release-branches)
  - [Cloud contract](#cloud-contract)
    - [Google Cloud adapter](#google-cloud-adapter)
    - [AWS adapter](#aws-adapter)
    - [Azure adapter](#azure-adapter)
  - [Results, summary and state](#results-summary-and-state)
  - [Guided sessions](#guided-sessions)
  - [Project type](#project-type)
  - [File recipes](#file-recipes)
  - [Settings changes](#settings-changes)
  - [Cloud audit step](#cloud-audit-step)
  - [Cloud drafts](#cloud-drafts)
  - [Publish drafts](#publish-drafts)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# repo-hardening

**Capability:** substrate:analytics

**Harness:** agnostic

The repository-hardening catalogue as data, the validator that keeps it consistent, and the selection of the management profile and the measures for one audit run.
The catalogue holds one entry per measure of the
[repository hardening design](https://github.com/apache/magpie/blob/main/docs/designs/2026-12-12-repo-hardening.md#catalogue),
and the `repo-hardening-audit` and `repo-hardening-apply` skills of the repo-health family read it.

## Prerequisites

- **Runtime:** Python 3.14+ via `uv`, with the sibling [repo-health-config](../repo-health-config/README.md) loader for workflow evidence.
- **CLIs:** `zizmor` 1.32.0 or later on `PATH` for workflow evidence only.
- **Credentials / auth:** None.
- **Network:** Runs fully offline on the local catalogue file and the project's config layers; the admin check and the GitHub settings are read by the caller through vetted ops and passed in as files.

## The catalogue

[`src/repo_hardening/catalogue.toml`](src/repo_hardening/catalogue.toml) has one `[[measure]]` table per measure.
The validator reads it with the standard library module `tomllib`.

| Field | Meaning |
|---|---|
| `id` | `H-<CATEGORY>-<NN>`, stable and never reused |
| `category` | The ID prefix: `BR`, `WF`, `SC`, `CL`, `DP`, `RL`, `CC`, `MN` or `ASF` |
| `title` | What the measure does, in one line |
| `check_kind` | List of `R` (repository files), `A` (GitHub API), `E` (external system) |
| `needs_admin` | `true` when the check reads a setting that only an admin can read |
| `applies_to` | `all`, or `asf` for the `H-ASF-*` measures |
| `priority` | `1` (critical) to `5` (exemplary): see [Hardening levels](https://github.com/apache/magpie/blob/main/docs/repo-health/hardening-levels.md) |
| `asf_priority` | Optional: the priority under the `asf` profile, where ASF-wide rules change what the measure is worth |
| `ctr_priority` | Optional, branch measures only: the priority under the `asf` profile when the project records `review_policy: ctr` |
| `detect` | What the check reads |
| `zizmor_audits` | zizmor audits that cover the measure |
| `routes` | `asf`, `self-admin` and `delegated`: how the change is made under each management model |
| `origin` | Where the measure comes from |

An `asf` measure has only the `asf` route.
A measure that applies to all repositories names no ASF-only system outside `routes.asf`.

## Workflow evidence

For `workflow-security-audit --hardening-json`, run from the adopting project's root with a local checkout of its upstream.
The default human report and remote batches keep their existing commands.

```bash
uv run --project <framework>/tools/repo-hardening repo-hardening-zizmor path/to/checkout --scratch <scratch>
```

`--project-root` selects the Magpie configuration independently of the scanned checkout.
Put `repo_health:` on its own line as in the template so both configuration layers expose their settings.
The tool reads `workflow_security_audit.enabled_rules` from the first configuration file, personal layer first.
`--enabled-rules injection fork-secrets`, for example, can narrow that list.
The validated `repo_health.hardening` opt-outs combine committed and personal decisions, including categories, through the `until` day in UTC.
The temporary zizmor configuration disables excluded audits unless another active measure needs the same audit.
The scan refuses non-regular workflow, action, Dependabot and pre-commit YAML inputs and runs with `--offline --quiet --no-progress --no-ignores --persona pedantic --format json --collect all`.
The pedantic persona includes permissions findings that regular mode omits.
If the filters disable `dangerous-triggers`, a second pass without configuration keeps only `pull_request_target` findings.

Stdout is JSON for one checkout.
`findings` keeps the audit, severity, primary path and one-based line, trigger when applicable, and all matching catalogue `measure_ids` (empty for an unmapped audit).
`disabled` lists excluded audits and `opted_out` names the active measures with their `personal` flags.
These are supporting diagnostics from the `zizmor` source.
Keep them separate from the file check's single result per measure.
In particular, H-WF-01 needs the repository's default token permission, and offline scans skip `impostor-commit` for H-WF-02.
The catalogue also maps `dependabot-cooldown` to H-DP-01, whose four-to-seven-day range differs from zizmor's default threshold.

Exit 0 means the scan completed, including zizmor finding exits 11–14.
Exit 1 means validation or scanning failed (`ok: false`), including collection warnings and invalid output.
Keep stderr and any returned findings, correct the failure and rerun.
Exit 2 is a usage error.

## The validator

Run these examples from the framework checkout.
The second command needs the audit skill's pages, which ship with the repo-health plugin.

```bash
uv run --project tools/repo-hardening repo-hardening-catalogue-validate
uv run --project tools/repo-hardening repo-hardening-catalogue-validate --pages-dir plugins/magpie-repo-health/skills/hardening-audit/checks
```

It refuses:

- duplicate IDs, and IDs that do not match `^H-(BR|WF|SC|CL|DP|RL|CC|MN|ASF)-\d{2}$`;
- a `category` that differs from the ID prefix;
- missing or unknown fields, and fields of the wrong type;
- `check_kind` or `applies_to` values outside the lists above, and a `priority`, `asf_priority` or `ctr_priority` that is not a whole number from 1 to 5;
- a `ctr_priority` on a measure outside the `BR` category;
- zizmor audit names that are not in the allowlist kept in the validator (`ZIZMOR_AUDITS`);
- `applies_to = "asf"` on an ID other than `H-ASF-*`, and the reverse;
- missing routes;
- ASF wording (`.asf.yaml`, INFRA, ATR, Boxer, Apache, ASF, `apache.org`, `commits@`, `private@`) in an `applies_to = "all"` measure outside `routes.asf`.

With `--pages-dir DIR` it also requires a page `DIR/<ID>.md` for every measure; the check is off by default.

The same checks are importable: `repo_hardening.validate(path, pages_dir=None)` returns the list of problems, empty when the catalogue is valid, and `repo_hardening.measures()` returns the entries.

In the framework checkout, the `repo-hardening-catalogue` prek hook supplies the audit skill's `checks/` directory.
The workspace tests also check that page IDs, evidence sources and management profiles match the catalogue.

The pages are maintainer references, independent of which checks the current audit implements.
For each ID, keep file, GitHub API and external evidence separate.
The report combines the results it receives without checking that every source for an ID was covered.
For a measure with several sources, a PASS from one source alone cannot establish an overall PASS.
For example, finding no publishing workflow tells you nothing about the live environment rules.
Report a confirmed shortfall as GAP, and leave an unreadable field UNKNOWN with a question for its owner.
A current opt-out with a reason stays visible as OPTED-OUT.
Use only the selected profile's route and compare declared settings with live values under `asf`.
Use permitted reads only.
For cloud checks without a configured provider, ask the maintainer and record the date of the answer.
The audit records its state but never changes repository settings or handles secret values.
Routes describe proposals for review, including work an administrator must perform when no vetted operation is available.

## Profile and measure selection

`repo-hardening-select` picks the management profile for one run of the `repo-hardening-audit` skill, then filters the catalogue by `applies_to` before any check runs.

```bash
uv run --project tools/repo-hardening repo-hardening-select --out <scratch>/hardening-selection.json
uv run --project tools/repo-hardening repo-hardening-select --permissions <workspace>/saved/repo-viewer-permissions.json --recorded delegated
```

- `asf` only when `project.md` declares `organization: ASF` (a `| organization | ASF |` table row or an `organization: ASF` line), read from the first config layer that has the file, personal layer first.
  An `apache/` remote or an `.asf.yaml` file never selects it.
- Otherwise the admin check decides: `self-admin` when the saved `repo-viewer-permissions` read has `admin: true`, else `delegated`.
  Without `--permissions` the command exits `3` with `"needs": "repo-viewer-permissions"`; `--permissions-unreadable` (the read failed) selects `delegated`.
- `applies_to = "asf"` measures are kept only under `asf`.
  Each kept measure carries the route of the selected profile only, so nothing about the other profiles reaches the output.
- `--recorded` takes the `management_model` recorded in `repo-health-config.md`; the summary says when this run selected a different one.

It validates the catalogue first and exits `1` with the problems when it is not valid.
Stdout is a short JSON summary (`profile`, `reason`, `admin_check`, `organization`, `organization_source`, `differs_from_recorded`, `catalogue_version`, `measure_count`, `by_category`); `--out FILE` writes the selected measures with their routes.
From Python, `repo_hardening.selection` exposes `read_organization`, `select_profile` and `applicable`.

`layers.py` is a copy of the config layer rule of `setup_preflight/layers.py`; `tools/setup-preflight/tests/test_layers.py` keeps the copies in step.

## File checks

`repo-hardening-check-files` checks the selected measures that read repository files against a local checkout, usually a shallow clone.

```bash
uv run --project tools/repo-hardening repo-hardening-check-files \
  --selection <scratch>/hardening-selection.json --repo <scratch>/clone --out <scratch>/hardening-files.json
```

- Every measure has one owner, so it gets exactly one record: the first entry of its `check_kind` decides (`R` files, `A` api, `E` external), except the measures in `checks_files.OWNER_OVERRIDES` (`H-ASF-03` belongs to the API checks).
  `checks_files.owner` applies the rule, `checks_files.CHECKS` holds one check per measure the file checks own, and measures owned elsewhere are skipped.
- `--out` gets `{"schema": 1, "profile": ..., "source": "files", "results": [...]}` with one record per checked measure: `id`, `status` (`PASS`, `GAP` or `UNKNOWN`), a one-line `evidence` (file and line, job, action; never a secret name or value) and, for `UNKNOWN`, `confirm`, the setting or file the maintainer can check.
- When a measure also has an API or external part, a file part that passes gives `UNKNOWN` with that part in `confirm`, and a file part that fails gives `GAP`.
- A file the checks cannot parse gives `UNKNOWN` for the measures that read it, never a guess.
- `.asf.yaml` is read only under the `asf` profile.
  Under any other profile the checks do not open it, and no record names it or an ASF system.
- H-ASF-06 reads two saved reads, `--allowlist <actions.yml>` (the `asf-allowlist` read) and optionally `--allowlist-issues <issues.json>` (the `asf-allowlist-issues` read), plus `--repository OWNER/REPO` for the comment marker.
  Without `--allowlist` it is `UNKNOWN`.
  `--default-branch NAME` with `--branch-root NAME=DIR` is the default branch as read from upstream: H-ASF-06 judges that copy and names the branch in the comment, while every other check reads `--repo`.
  With the issues and that copy, a passing record also carries `asf_report`, a list of `{issue, body}` drafts, one per matching open sub-issue that has no Magpie comment yet.
  The H-ASF-06 record carries `asf_report_notes`, whatever its status: why no comment was drafted (the default branch judged from the checkout, the issues not read, a sub-issue whose comments were not read completely), outside the length-capped `evidence`.
  A workflow's trailing comment goes into the comment as the version only when it reads as one (`v1.2.3`, `5`, `v2-rc.1`).
  `asf_allowlist.py` holds the reader, the classification and the comment body.
- Stdout is a short JSON summary (`profile`, `source`, `checked`, `counts`, `out`); a missing checkout or a selection without measures exits `1`.

The checkout is untrusted input and is only read: regular files inside it, no symbolic links (a link reads as absent), no FIFOs or devices, nothing above 2 MiB, nothing executed or imported.
Workflows, Dependabot and hook configuration are parsed with `yaml_subset.py`, a standard-library reader for the YAML those files use; it names the line it cannot read.

The tests run each check against fixture repositories under `tests/fixtures/repos/`: `hardened` passes every file measure, `weak` fails every one, and `generic` holds an `.asf.yaml` that a non-ASF profile never reads.
Their paths spell `.x` as `dot-x` and carry a `.fixture` suffix on manifests, so that no tool in this repository takes them for its own configuration.

## API checks

`repo-hardening-check-api` checks the selected measures that read the GitHub API.
It makes no network call: it reads the outputs of the `repo-hardening-audit` vetted reads (`tools/vetted-ops/src/vetted_ops/ops_repo_settings.py`), saved into the vetted-ops `<workspace>/saved/` directory.

```bash
uv run --project tools/repo-hardening repo-hardening-check-api --selection <scratch>/hardening-selection.json \
  --reads <workspace>/saved --repo . --out <scratch>/hardening-api.json
vetted-op-read --caller repo-hardening-audit --save ruleset-get-42.json ruleset-get 42
```

- **Which measures.** `check_kind` lists the kinds of check a measure needs, main one first; a measure whose first kind is `A` is checked here.
  `OWNER_OVERRIDES` in `checks_api.py` adds H-ASF-03, whose other part is a mailing-list check rather than a file check.
  Measures owned by the file checks get no record from this command.
- **Saved reads.** Each read is saved as `<op>.json`, or `<op>-<arg>.json` for a read with a parameter; a character a save name cannot hold (`/` in a branch name) becomes `_`.
  When a read is missing the command writes nothing and exits `3` with `"needs"`: one `{"op", "args", "save"}` entry per read to run.
  Reads that depend on another (one `ruleset-get` per active ruleset, `branch-protection-get` for the default branch, the policies and secret names of each environment) are asked for once the read they depend on is saved, so a run can take more than one round.
- **Failed reads.** `vetted-op-read --save` saves nothing when a read fails; pass the save name with `--failed <name>` (repeatable).
  A failed read yields UNKNOWN, with `confirm` naming the setting to check, never a GAP.
  The API answers 404 both for "off" and for "not visible" on `branch-protection-get` and `dependabot-alerts-status`, so there a failed read counts as "off" only when the viewer is known to be an admin.
- **Measures without a read.** Where the grant has no read for a setting (collaborators, deploy keys, the OIDC subject format, the private advisory intake, the code scanning default setup), the measure is UNKNOWN with the setting to confirm.
- **Checkout.** `--repo` is a checkout of the repository.
  The secret checks compare the stored secret names with the secrets the workflows reference.
  H-RL-08 and H-RL-11 find the jobs that upload to a package registry in the workflows and check their environments:
  H-RL-08 that the environment deploys only from tags, that a tag ruleset with no bypass blocks updating and deleting those tags, and that a tag ruleset lets only a team (the release managers) create them;
  H-RL-11 that the environment has required reviewers with prevent self-review, and that the upload job reads the run's approvals to refuse the starter's.
  Without `--repo` both are UNKNOWN.
  Under the `asf` profile, H-ASF-03 also parses `.asf.yaml` with `yaml_subset.py` (YAML 1.1 booleans; anchors, aliases, tags and a second document are refused) and compares the `github` keys it declares (`protected_branches`, `rulesets` by name, `environments`, `pull_requests`, `enabled_merge_buttons`, `dependabot_alerts`) with the live settings; each difference is listed in the GAP evidence.
  Under other profiles `.asf.yaml` is never opened.
- **Output.** `--out` writes `{"schema": 1, "profile", "source": "api", "results": [{"id", "status", "evidence", "confirm"}]}` in catalogue order, `confirm` only for UNKNOWN.
  Stdout is a short summary with the count per status.

Secret checks see names only: the reads never return a value, and the variable reads are not used.

## Release branches

`repo-hardening-branches` proposes the live release branches to audit besides the default branch, and reads their workflow files.
It makes no network call: it reads only the vetted reads the audit saved.
While reads are missing it exits `3` with `"needs"`, as `repo-hardening-check-api` does.

```bash
uv run --project tools/repo-hardening repo-hardening-branches plan --repo . --saved-dir <workspace>/saved \
  --default-branch main --out <scratch>/branches.json
uv run --project tools/repo-hardening repo-hardening-branches files --saved-dir <workspace>/saved \
  --branch release/1.x --out-dir <workspace>/branches
```

- **`plan`.** Needs one `branch-heads <pattern>` read per pattern (`--pattern`, default `DEFAULT_PATTERNS` in `branches.py`) and one per declared branch, plus `run-list`.
  A branch is live when its head commit is at most 365 days old; a recent workflow run is shown as `last_run` and never makes a branch live.
  Declared branches come from the `Release branches currently in flight` bullets of `release-trains.md` (`--project-config`, else the config layers) and the `target-branch` entries of `.github/dependabot.yml`; a declared branch with no head is listed under `missing`.
  `--previous B` (repeatable) names the branches of an earlier summary, and `--from-state` adds the ones the last audit recorded in `repo-health-state.json`; those that no longer exist are listed under `dropped`.
  A state that cannot be read is listed under `unreadable` and adds no branch.
  A failed `branch-heads` read sets `settled` to false, and an earlier branch whose own read did not come back goes under `unverified`, never `dropped` or `missing`; only a settled plan may replace the recorded list with `--branches-confirmed`.
  `--not-granted branch-heads` (or `run-list`) asks for none of that operation's reads and gives one `unreadable` line naming the grant to add.
  `--out` writes `{"settled", "candidates", "missing", "dropped", "unverified", "unreadable"}`.
- **`files`.** For each `--branch`, needs `repo-tree <branch>`, then `repo-file-text <path> <branch>` for each `.github/workflows/*.yml|yaml` and each `action.yml|yaml`, and writes them under `<out-dir>/<branch_dir>/`, where `/` in the branch name becomes `__`.
  A branch whose name the read operations refuse as a ref (a `+`, for example) is reported under `unreadable`, and no read is asked for it.
  While any file of a branch is unread (or its listing failed over a directory an earlier run left), the directory carries `.magpie-incomplete` listing the unread paths; `repo-hardening-check-files` treats such a `--branch-root` as a branch not read (H-WF-02 and H-ASF-06 UNKNOWN naming it and the paths, no comment drafted), and a run that reads everything removes the marker.
- **Selection.** `repo-hardening-select --release-branch B` (repeatable) records the confirmed branches as `release_branches` in the selection file and the summary.
  `--branches-confirmed` (implied by `--release-branch`) sets `release_branches_confirmed`, also for an empty list; only such a run replaces the list recorded in the state.
- **Coverage.** `repo-hardening-check-files --release-branch B` (repeatable, on top of the selection's `release_branches`) names the confirmed branches: one without a `--branch-root` leaves H-WF-02 and H-ASF-06 UNKNOWN with the branch named, so no sub-issue comment is drafted.

## Cloud contract

[`src/repo_hardening/cloud/contract.py`](src/repo_hardening/cloud/contract.py) defines the frozen provider-neutral records and the read-only `CloudAdapter` protocol for identity discovery, trust, static credential metadata, permissions, session limits, storage protection and last use.
Adapters represent a field hidden by a permission error with `Unknown`, while `None` means that the provider does not record or support that field.
For `StaticCredential.last_used`, adapters use `NeverUsed` only when the provider explicitly reports that the credential has never been used, such as the N/A result from AWS `get-access-key-last-used`.
`collect_snapshot` calls the operation interface and keeps only normalized records, including the `owner/name` repository passed to identity discovery.
`evaluate_cloud` applies one set of pass rules to H-CL-01 through H-CL-08 and H-CL-13 through H-CL-15 and emits the same `PASS`, `GAP` and `UNKNOWN` result records as the other checks.
An unreadable field remains in the evidence, but does not hide a definite GAP found in other readable data; UNKNOWN is used only when no gap is established.
Workflow facts that the cloud contract cannot discover, including purpose, longest job duration, whether the cloud change was applied before the relying workflow, whether a current workflow logs in as each identity, the unused-credential cutoff and expected OIDC subjects, are explicit `EvaluationParameters`; a missing required mapping key makes its dependent measure UNKNOWN with a `not configured` reason.
H-CL-02 accepts the GitHub Actions issuer with an optional trailing slash or one enterprise-slug path, and accepts either the default repository/environment subject or a wildcard-free customized key:value subject that names an environment and the repository.
Expected numeric repository and owner IDs are resolved and compared only when a subject carries the corresponding claim, so an absent, unreadable or invalid expected numeric ID does not affect a default `repo:` subject.
A customized subject that identifies only `repository_id` is UNKNOWN until an expected ID confirms that it belongs to the snapshot repository.
H-CL-03 matches normalized action text case-insensitively and treats only a bare `*`, a service-wide `<service>:*` (including `*:*`), and a provider-wide role wildcard as a definite wildcard-write GAP.
Other `*` or `?` action patterns are UNKNOWN with a request to confirm that they are read-only, unless the adapter's `wildcard_write` field already establishes a GAP; resource `*` alone is not rejected because the contract cannot distinguish read-only actions that require it.
H-CL-04 also matches actions case-insensitively.
For a provider without deny rules, only Allow grants are considered and an overlap exists when the unneeded action and grant patterns can match a common action; provider action globs use `*` for any run and `?` for one character, with brackets treated literally.
For a provider with deny rules, a matching Deny covers a service only when its normalized resources are empty (the provider expresses no resource scope) or contain the exact `*` resource; a resource-scoped deny does not provide service-wide coverage.
Predefined roles such as `roles/editor` cannot be expanded by this contract and must reach it as effective actions when that distinction matters.
H-CL-05 requires `applied_before_workflow[identity]` to be true: false is a GAP, while a missing, unreadable or invalid value is UNKNOWN with a request to confirm that the cloud change preceded the relying workflow.
It rejects non-positive maxima and maxima shorter than the longest job before consulting a provider floor, so a definite duration GAP wins over irrelevant floor uncertainty.
A maximum passes only when it is between the longest job and the greater of that duration and the configured provider floor, inclusive; AWS defaults to a `3600`-second floor, and a maximum above the longest job is UNKNOWN when the provider has no configured floor, with a request to confirm whether the provider permits a lower lifetime.
H-CL-06 interprets `lifecycle_owner_hint` per storage target: the hint names the one place that owns that target's lifecycle configuration, while different targets may have different owners.
`StorageProtection.retention_days` is how long an earlier version of an object stays recoverable: with versioning on, the age at which noncurrent versions are deleted, or `UNBOUNDED` when no lifecycle rule expires them; with versioning off, the soft-delete period; a locked retention policy is a floor in both cases, and a lifecycle `Delete` on the current object's age does not shorten it.
`None` still means the provider does not record retention (UNKNOWN for H-CL-06), while `UNBOUNDED` passes because keeping earlier versions without expiry is the strongest setting.
H-CL-07 compares every cloud identity with `referenced_by_workflows[identity]`: false is a GAP because no workflow uses the identity any more, true passes the identity check, and a missing or unreadable value is UNKNOWN with a request to confirm that a workflow still logs in as that identity.
Identity `last_used` is supporting evidence only and never decides its status.
Static credentials retain the time rule: last use before the cutoff is a GAP; `NeverUsed` with creation before the cutoff is a GAP and with creation on or after it passes; `NeverUsed` with missing, unreadable or invalid creation and `last_used=None` are UNKNOWN.
H-CL-08 requires every actual and expected subject to pass the H-CL-02 repository/environment subject validator before equal sets can PASS; empty, wildcarded, malformed or wrong-repository subjects are GAPs even when both sets are identical.
No measure about the CI identities (H-CL-01 to H-CL-08 and H-CL-15) can PASS on identities nobody looked at: an empty discovery is UNKNOWN, and so is a configured identity that every adapter's `undiscovered_identities` operation reports discovery left out.
H-CL-09 through H-CL-12 inspect configuration as code and remain part of T20b rather than this evaluator.

Every provider adapter reuses the recorded scenarios and harness under [`tests/cloud/conformance/`](https://github.com/apache/magpie/blob/main/tools/repo-hardening/tests/cloud/conformance).
The suite covers pinned trust, unpinned trust, a static key, wildcard write, versioning off, CI version deletion, a short session, an identity no current workflow uses (with stale last use retained as evidence), and a permission error that must yield UNKNOWN rather than GAP.
An adapter whose provider cannot state the shared records verbatim passes `load_scenario` a provider overlay that restates the records and workflow facts in that provider's terms.
An overlay never touches an expected result except to turn it into UNKNOWN, with the reason the provider's reads cannot decide that measure, so no provider can pass a measure the shared scenario does not.

### Google Cloud adapter

[`src/repo_hardening/cloud/gcp.py`](src/repo_hardening/cloud/gcp.py) calls only the Google Cloud reads of the closed `vetted-op-cloud` catalogue.
Its default runner launches `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud --caller repo-hardening-audit [--scope <project>] <operation> name=value …` without a shell; exit codes 2 and 3 (refused) and 4 (the `gcloud` call failed) become `Unknown` with a reason, as does output that is not JSON.
A CI identity is a service account of the project that a principal of a workload identity pool with the GitHub Actions issuer may impersonate, through `roles/iam.workloadIdentityUser`, `roles/iam.serviceAccountTokenCreator`, `roles/owner` or a custom role on the account, the project or an ancestor.
Its ID is the account ID (the part of the email before `@`) and its scope the project; every read names the account by its email, and IAM bindings match the member string `serviceAccount:<email>` only.
Trust combines every active provider of every pool that can impersonate the account: different issuers are `Unknown("multiple issuers on one identity: …")`, and providers with different attribute mappings or conditions leave subjects, pins and conditions `Unknown`.
Subjects come from `principal://…/subject/<sub>` members when `google.subject` maps from `assertion.sub`; attribute, group and pool-wide principal sets become wildcard subjects, which H-CL-02 and H-CL-08 report as gaps.
Numeric repository and owner pins come from `&&`-joined equality conditions or from every subject; a condition with other operators is `Unknown`.
Permissions are the roles bound to the account on the project, the supplied organization and folder policies, the project's service accounts and the supplied bucket policies, each grant naming the resource it was bound on; basic and `<service>.admin` roles are a wildcard write, and custom roles, whose permissions no catalogue read returns, make it `Unknown`.
A `group:` member that holds a role makes the grants `Unknown`, because group membership is not readable.
Deny policies and key and account last use have no catalogue read and are always `Unknown`.
The organization and folder policies, each storage target's bucket IAM policy and the credential-lifetime list constraint are read by the adapter itself when the constructor inputs (`ancestor_policies`, `bucket_policies`, `lifetime_extension`) are not passed, through `gcp-projects-get-ancestors-iam-policy`, `gcp-storage-bucket-get-iam-policy` and `gcp-org-policy-describe-lifetime-extension`; a passed input is used as given.
A path-style storage target counts for its bucket.
An ancestor of an unexpected type, a failed read, and a constraint of an unrecognised shape (the v2 `spec.rules` form, a deny-only list, an empty `listPolicy`) are `Unknown`; without the ancestor policies, discovery itself is `Unknown`, while a failed bucket read leaves `Unknown` only the checks that use that bucket.
The lifetime read needs the impersonated service account to be able to read organization policy (`orgpolicy.policy.get`).
The token lifetime is the fixed one-hour cap, or twelve hours when `constraints/iam.allowServiceAccountCredentialLifetimeExtension` lists the account's email, and `PROVIDER_MINIMUM_SESSION_SECONDS` gives the provider floor for H-CL-05.
A storage capability is true as soon as a read grant holds a delete or bucket-update role, and false only when every policy that could grant it was read.
Bucket protection reads versioning, soft delete, the retention policy and lifecycle `Delete` rules; with versioning on, `daysSinceNoncurrentTime` sets retention, any other noncurrent `Delete` condition (`numNewerVersions`, `noncurrentTimeBefore`, or `isLive: false` without `daysSinceNoncurrentTime`) reports `Unknown`, and no noncurrent `Delete` rule reports `UNBOUNDED`; with versioning off, retention is the soft-delete days, and a retention policy is a floor in both cases. Cloud Storage lifecycle rules carry no name, so the lifecycle owner is `None` and H-CL-06 stays UNKNOWN.
Service accounts outside `<project>.iam.gserviceaccount.com`, which the catalogue refuses, and predefined roles granted directly to pool principals on the project or above make discovery `Unknown`.
A custom role granted that way makes the permissions `Unknown`, and a bucket role counts as CI's own.
A pool of another project counts as CI when its principal names this repository or its owner; any other principal of such a pool is `Unknown`, which matters only where the account it reaches could change the logging or the storage.
H-CL-06 and H-CL-15 follow impersonation from service account to service account, on the accounts' own policies and on the project's and its ancestors': a role that gives a token, a key or the account's IAM policy proves it, while `roles/iam.serviceAccountUser` or a custom role leaves it `Unknown`.
A disabled account is followed only through a role that can enable it; a role on it that the adapter does not know, or a policy it cannot read, leaves that account `Unknown`.
The providers of each workload identity pool take a round of reads of their own, so a project with many pools can reach the round limit and end `Unknown`.
A `principalSet://…/type/ServiceAccount` of this project or an ancestor, `allUsers` and `allAuthenticatedUsers` include every CI account, and whether a `domain:` member does is `Unknown`.
For H-CL-15 a predefined role counts as harmless only when the adapter lists it as holding no logging or project `setIamPolicy` permission; any other unlisted role, and a role on the project that lets CI act as its service accounts, are `Unknown` unless an account reached that way proves a GAP.
In sink and exclusion filters `:` is a case-insensitive substring match on the full log name, and a comparison the adapter cannot settle is `Unknown`.
Grants in the IAM policies of other resources than the project's service accounts and the supplied buckets are outside this adapter's reads.

### AWS adapter

[`src/repo_hardening/cloud/aws.py`](src/repo_hardening/cloud/aws.py) accepts an injected operation runner and calls only the AWS reads in the closed `vetted-op-cloud` catalogue.
It discovers GitHub Actions OIDC roles, normalises trust conditions, managed and inline policy versions, access-key metadata, role session and last-use facts, and S3 versioning, lifecycle and Object Lock configuration.
IAM users whose static access keys are used by CI must be supplied explicitly through the optional `iam_users_by_identity` constructor mapping from discovered role name, or role ARN, to IAM user names.
A role ARN of an account that `audited_accounts` does not list is an undiscovered identity, and `audited_projects` does the same for a Google Cloud service account.
Without a mapping, that identity's credential result is `Unknown` rather than a false empty result.
The audit fills it from `cloud.aws.iam_users` in `repo-health-config.md`.
Numeric repository and owner pins are read from exact `repository_id` and `repository_owner_id` trust conditions, or from exact numeric claims in every subject value, and are compared with the optional numeric IDs supplied to the adapter constructor.
Denied reads remain field-specific `Unknown` values; `NoSuchLifecycleConfiguration` and `ObjectLockConfigurationNotFoundError` mean readable absence, and an AWS `AccessKeyLastUsed` response with no date and service `N/A` is `NeverUsed`.
Only enabled lifecycle rules contribute retention and owner hints.
With versioning on, the shortest `NoncurrentVersionExpiration.NoncurrentDays` sets retention, no noncurrent expiry rule reports `UNBOUNDED`, and a rule using `NewerNoncurrentVersions` or an unreadable age reports `Unknown`; `Expiration` rules for current objects do not shorten retention.
With versioning off, retention is `0` because S3 has no soft delete.
An Object Lock default retention is a floor for finite retention and leaves `UNBOUNDED` unchanged; retention years are normalized as 365 days per year.
The adapter refuses to treat an AWS response marked `IsTruncated` as complete because the closed catalogue exposes no pagination token parameters (the AWS CLI normally auto-paginates these operations).
It does not expand IAM variables or simulate every `Condition` operator: `StringEquals`, `StringLike`, and their set-operator forms are normalised, while an unsupported operator on a subject or audience makes that field `Unknown`.
Conditional Deny statements and Deny statements with `NotResource` are omitted from normalized denies because they do not reliably deny the whole service scope; capability cancellation likewise requires an unconditional whole-target Deny.
S3 `MFADelete` is recorded by the versioning read but is not modeled separately by the current provider-neutral `StorageProtection` contract; `delete_protection` remains based on Object Lock.
The adapter reads the policy of the trail's log bucket through `aws-s3api-get-bucket-policy`, and only that bucket: the policies of the buckets a project publishes to are not read.
A statement that allows a CI identity `s3:DeleteObject`, `s3:PutBucketPolicy` or `s3:PutLifecycleConfiguration` on the log bucket is a GAP, `NoSuchBucketPolicy` adds no grant, and an unreadable or unparsable policy is `Unknown`.
IAM user policies are not read because the closed `vetted-op-cloud` catalogue has no operation for them, so an identity whose configured IAM user has an access key makes H-CL-15 `Unknown`.
For H-CL-15 a role that may change its own policies is a GAP, and one that may change other identities, or assume or pass roles by wildcard or in another account, is `Unknown`.
A named role of the same account that CI may assume or pass is read and judged by its own policies; its trust policy is not evaluated, so a role that reaches the logging is `Unknown` rather than a GAP.
A role whose trust names the CI role, its session or everybody needs no grant, so it is followed too, from the role list alone, and proves a GAP unless a condition or a permissions boundary may stop it.
A role or policy name `vetted-op-cloud` would refuse is never planned, and makes that role `Unknown`.
An effective role identity-policy grant, with `s3:PutLifecycleConfiguration` counting beside the delete and bucket-change actions, makes `ci_can_delete_versions` or `ci_can_change_protection` true, an empty CI-identity discovery makes it `Unknown("no CI identities were discovered")`, and otherwise the field is `Unknown("bucket policy not read")` rather than a pass.

### Azure adapter

[`src/repo_hardening/cloud/azure.py`](src/repo_hardening/cloud/azure.py) calls only the Azure reads in the closed `vetted-op-cloud` catalogue through `default_azure_runner`, launching `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud --caller repo-hardening-audit [--scope <subscription>] <operation> name=value …` without a shell.
It normalizes federated credentials on Entra app registrations and user-assigned managed identities, password and certificate credentials, RBAC role assignments, and blob-service properties.
Any `vetted-op-cloud` refusal, permission denial, missing launcher, or unparsable JSON response fails closed to `Unknown` rather than crashing or reporting empty permissions or credentials.
Numeric `repository_id` and `repository_owner_id` pins and `environment` pinning are derived from the federated credential subject claims via `_subject_claims`, and multiple or missing issuers fail closed as `Unknown`.
A configured identity is a client ID string, `{client_id, kind: app}` (read through `az-ad-app-show`) or `{name, kind: managed-identity, resource_group}` (read through `az-identity-show`).
The adapter takes each storage account's resource group from `az-storage-account-show`; a storage target reaches it as an account name, and a non-blob endpoint is `Unknown`.
Role assignments include those held through groups.
Managed Identity Contributor, Managed Identity Operator and the Azure Red Hat OpenShift roles that federate or assign identities, and a write or custom role on a managed identity that is no CI identity, make H-CL-15 `Unknown`; a write role on a resource group that may hold an identity is not reported.
Only exact built-in role names count as harmless: a custom role at a broad scope (H-CL-03) or one that reaches the logging (H-CL-15) is `Unknown` even when its name says reader, unless its name says it writes, which H-CL-03 reports as a gap.
Key Vaults come from `cloud.azure.key_vaults` as full resource IDs, which the policy's `[cloud.azure] key_vaults` must also list.
Deny assignments, Entra ID token lifetime policies, identity last use, password/certificate last use, and storage lifecycle or immutability rules have no `vetted-op-cloud` reads and remain `Unknown` or `None` as required by the contract.
With blob versioning off, disabled `deleteRetentionPolicy` maps to `0` retention days and enabled soft delete maps to its configured day count; with versioning on, lifecycle and immutability rules are not read so retention stays `Unknown`, and a response without a versioning state reports `Unknown("storage versioning is not reported")`.

## Results, summary and state

`repo-hardening-report` combines the check results of one run, applies the opt-outs, prints the summary as Markdown and records the run.

```bash
uv run --project tools/repo-hardening repo-hardening-report \
  --selection <scratch>/hardening-selection.json \
  --results <scratch>/hardening-files.json <scratch>/hardening-api.json \
  --config <scratch>/hardening-config.json --out <scratch>/hardening-summary.json
```

Every check command writes the same result file, and `--results` takes one or more of them:

```json
{"schema": 1, "profile": "self-admin", "source": "files",
 "results": [{"id": "H-WF-04", "status": "PASS", "evidence": "no pull_request_target trigger"},
             {"id": "H-WF-14", "status": "UNKNOWN", "evidence": "403", "confirm": "the workflow permissions setting"}]}
```

- A file whose `profile` differs from the selection, whose `source` is not `files` or `api`, or that carries a status other than `PASS`, `GAP` or `UNKNOWN` is refused (exit `1`).
  `OPTED-OUT` is set only here.
- A selected measure no file covers is `UNKNOWN`, with the catalogue's `detect` as what to confirm.
  A measure's owner is its first `check_kind` entry (`R` files, `A` API, `E` external); an external one is marked as checked outside the repository and its settings.
  A measure in two files keeps the less favourable status, with a warning.
- `--config` takes the saved output of `repo-health-config hardening`.
  An opt-out (per measure, or per category from `opt_out_categories`) makes the measure `OPTED-OUT` and keeps the checked status beside it.
  It holds through its `until` day (judged on `--today`, default today in UTC); after that the checked status applies again and the opt-out is listed as expired.
  Opt-outs from the personal layer are marked as personal.
- Each measure gets a priority level: the catalogue's `priority`; under `asf`, its `asf_priority`, and its `ctr_priority` when the config records `review_policy: ctr`;
  and above all of them, the config's `priority_overrides` entry (a number from 1 to 5 or a level name).
  `--review-policy rtc|ctr` passes an answer the maintainer gave during the run; it applies only when none is recorded, and the summary asks to record it.
  Measures are listed by level, then catalogue order.
- The target level is the config's `target_level`, else the one its `project_type` suggests, else the one the type in `--project-type` (the `repo-hardening-project-type --out` file) suggests.
  With none of them, every measure is in scope.
- The summary starts with the project type and target level and what they mean, the five levels, and counts per level and per category.
  Then, per category, the GAP and UNKNOWN rows within the target (priority, evidence, what to confirm, route) and the opted-out measures with their reason;
  then the open measures beyond the target, listed apart.
- The requests section lists the GAP and UNKNOWN measures within the target whose route under the selected profile is a request to someone else (INFRA under `asf`, the repository or organisation admins under `delegated`), grouped by recipient, with `admin_contact` as the channel.
- The run is recorded in `repo-health-state.json` through [`setup_preflight/repo_health_state.py`](https://github.com/apache/magpie/blob/main/plugins/magpie-setup/skills/setup/setup_preflight/repo_health_state.py): `last_checked_at`, the catalogue version, the inputs fingerprint and the status per measure, from which the pre-flight suggestion counts the GAPs.
  The selection's `release_branches` go into the `--out` summary (`[]` when none), and into a `hardening_branches` block of the state, which the next audit's `repo-hardening-branches plan --from-state` reads; the block sits at the top level, so a pre-flight checker that predates it still reads the file.
  The module is loaded from `plugins/magpie-setup/skills/setup` of the framework, else from the per-user `~/.cache/apache-magpie/preflight` of a marketplace install (the copy under `projects/<key>/` installed for this very tree, then the shared one), or from `--preflight-dir`, which is never replaced by that fallback.
  A state file that does not load is left as it is, and the summary says so.

`--out FILE` writes the same summary as JSON: `target`, `review_policy`, `by_priority`, `counts`, `by_category`, `results` in listing order (each with `priority`, `level` and `priority_source`), `expired_opt_outs`, `requests`, `warnings` and `state`.

## Guided sessions

`repo-hardening-guide` keeps a guided hardening session in the `hardening_guide` block of `repo-health-state.json`, next to the audit results, so a session can be paused and resumed by any agent on the checkout.
Every subcommand takes `--project-root` and `--preflight-dir`, prints JSON (`ok`, `session`, `recap`, and `changes` for `reconcile`) and exits `1` with `{"ok": false, "error": ...}` on a refusal.

```bash
uv run --project tools/repo-hardening repo-hardening-guide start \
  --summary <scratch>/hardening-summary.json --depth targeted --known-term code-owners
uv run --project tools/repo-hardening repo-hardening-guide mark --measure H-BR-01 --status applied --note "PR 12"
uv run --project tools/repo-hardening repo-hardening-guide pause
```

- `start` plans the open measures within the target level from the `repo-hardening-report --out` file, and refuses while an active or paused session exists unless `--replace` is given; `--replace` keeps the session's `pointer` answer.
  Without `--summary` it saves the learning choice with an empty plan, so a pause before the first audit keeps it; the first `reconcile` then builds the plan.
- `show`, `resume`, `finish` and `discard` read or change the session; `discard` removes only the guide block and keeps the audit results.
  `discard` also removes a block this version cannot read (a key a newer guide added, a damaged value), which the other subcommands refuse with `{"ok": false}`; `start --replace` replaces such a block.
  The audit only needs the block to be an object, so a block the guide cannot read never stops the audit from recording its results.
- `pause [--step N]` pauses the session and records the guide step (1 to 7) to pick up from; without `--step` no step is kept, and `resume` clears it.
- `reconcile --summary FILE` brings the plan in line with a fresh audit and lists what changed.
  Pulled-in measures stay in the plan whatever the target, and deferred ones stay in `later` until they pass.
  When the target is lowered, `pending` and `skipped` measures beyond it move to `later`; `in_progress`, `applied` and `opt-out-proposed` ones stay in the plan with their notes.
- `defer --measure ID` moves a planned `pending` or `skipped` measure to `later` (any other status is refused) and records it in `deferred`; `pull --measure ID [--summary FILE]` moves a measure from `later` into the plan as a pinned `pending` item, at its level from the summary, else from the catalogue.
- `mark` takes a status from the state module's item statuses other than `verified`, which only `reconcile` sets from a PASS, and a note of at most 120 characters.
- `set-learning` changes the depth and known terms, and `start` and `set-learning` take each `--known-term` as a glossary slug (lowercase words joined by hyphens, at most 40 characters).
- `set-pointer memory|none` records whether a reminder is kept in a memory store.
- A change is saved only after the new block validates; a refusal, or a state file that does not load, leaves the file as it is.

## Project type

`repo-hardening-project-type` infers what kind of project the repository is and the target level that suits it; read-only:

```bash
uv run --project <framework>/tools/repo-hardening repo-hardening-project-type \
  --repo . --config <scratch>/hardening-config.json --out <scratch>/hardening-type.json
```

- `infrastructure` when a workflow logs in to a cloud account or runs a job on a self-hosted runner, or the config sets up a cloud provider;
  else `publishing` when a workflow publishes (publishing actions, or commands such as `twine upload`, `npm publish`, `mvn deploy`, `docker push`, `gh release upload`);
  else `active` when the local git history of the last year has at least 24 commits, 3 authors or one tag, or cannot be read;
  else `quiet`.
- It prints the `project_type`, what it `means`, the `target_level` it suggests, the evidence (`signals` as `file:line` lines, `activity`, `notes`),
  the type `recorded` in the config and whether it `differs_from_recorded`, and `guidance`: every level and type in one line each, for the maintainer choosing.

The types suggest `essential` (quiet), `standard` (active) and `advanced` (publishing, infrastructure).
[Hardening levels](https://github.com/apache/magpie/blob/main/docs/repo-health/hardening-levels.md) explains the levels and types for maintainers.

## File recipes

`repo-hardening-apply-files` edits a local checkout so that the GAP measures of a summary pass their file checks.
The `repo-hardening-apply` skill runs it twice: once to show the diff, and once with `--write` after the user approves it.

```bash
uv run --project tools/repo-hardening repo-hardening-apply-files \
  --summary <scratch>/hardening-summary.json --repo . --repository <owner>/<name> \
  --refs-dir <scratch>/hardening-refs --diff <scratch>/hardening-apply.diff \
  --drafts-dir <workspace>/hardening-apply [--write]
```

| Measure | What the recipe changes |
|---|---|
| H-WF-01 | Adds `permissions: contents: read` at the top of a workflow without one; a broader top-level block becomes `contents: read`, and each job without its own block gets the earlier one, so no job loses access. |
| H-WF-02 | Pins each action to the commit its ref names, with the most specific tag on that commit as the version comment; pins images to the digests given with `--image-digest`. |
| H-WF-03 | Sets `persist-credentials: false` on `actions/checkout`, except in jobs that push. |
| H-WF-04 | Drops `pull_request_target` when the workflow also runs on `pull_request`, else renames it; moves event values out of `run:` and `github-script` scripts into step `env:` entries. |
| H-WF-05 | Adds the repository and head repository guard to each pull request job (joined to an existing one-line `if:`), and adds `.github/workflows/cancel-fork-runs.yml` when no scheduled workflow cancels fork runs: every five minutes it cancels each run, in any waiting or running status, whose head repository is not this one (a deleted fork included), reading run metadata only. |
| H-WF-15 | Removes `insecure-external-code-execution: allow` from Dependabot. |
| H-DP-01 | Adds the missing ecosystems to `dependabot.yml` (or creates it), and a five-day cooldown and version and security groups to each entry. |
| H-BR-06 | Appends `CODEOWNERS` rules for `.github/`, the settings files and the release scripts, with `--owners` or the owners of the file's last rule; a file name that is not a plain path (`[A-Za-z0-9._/-]`) is listed under `manual`, never written. |
| H-CC-01 | Adds the private contact (`--contact`, else GitHub's private form for `--repository`) and the answer time (`--response-days`) to `SECURITY.md`, or creates it. |
| H-ASF-01 | Under `asf` only: removes `bypass_teams` and `Team` entries from `.asf.yaml`, and adds the `check-asf-yaml-no-teams` hook (a `pygrep` hook, no script) to the pre-commit configuration. |

- **Selection.** Without `--measure`, every GAP measure of the summary that has a recipe; with it, only the measures named.
  The `H-ASF-*` recipes are refused under any other profile, and no other recipe opens `.asf.yaml` there.
- **Line edits.** A recipe finds the lines to change from the parsed file and inserts, replaces or removes only those, so comments and the formatting of the rest of the file stay as they are.
  Each recipe reads the state it changes first, so a second run changes nothing.
  What it cannot change safely (a download without a checksum, an unpinned install in a `run:` step, an `if:` written as a block scalar, an action ref that is not found) is listed under `manual` with the file and line.
- **Release branches.** `--branch <B>` is for a worktree of release branch `B` (the skill checks it out and runs the tool there): only H-WF-02 applies, the PR title ends with ` on <B>`, and the result carries `"base": "<B>"`.
  `--default-branch` names the default branch, so `--branch` equal to it means no release branch.
  On the default branch, H-DP-01 adds a grouped, cooled-down `github-actions` block with `target-branch: <B>` for each confirmed `release_branches` entry of the summary that has none, leaving the existing blocks byte-identical.
  Renovate is never edited: the branches it leaves out are listed under `manual`.
  H-WF-02 on the default branch with `release_branches` always brings H-DP-01 with it, also when only `--measure H-WF-02` was asked for, with a note saying so; under Renovate that H-DP-01 edits nothing and only lists the branches left out.
- **ASF allowlist.** Under `asf`, `--allowlist <actions.yml>` steers each pin: an action with an entry is pinned to the newest commit the entry lists (open-ended first), with its tag as the version comment, and an action pinned to a listed commit is left alone.
  An entry that lists no commit is pinned to the newest release tag, and the PR body lists it under "For Infra to list".
  Actions under `apache/`, `actions/` and `github/`, and actions with no entry, are pinned to their newest tag as before.
- **Action refs.** The tool makes no network call.
  When a ref is missing it exits `3` with `"needs"`: one `{"repository", "save", "command"}` entry per action repository, where `command` is the `git ls-remote --heads --tags` read whose output goes to `<refs-dir>/<save>`.
  `--no-resolve` lists the unresolved refs under `manual` instead.
- **Output.** `--diff` gets the unified diff; `--drafts-dir` gets `paths.txt` (the changed files, for `vetted-op-checks` and `git-stage`), `commit-message.txt` and `pr-body.md`, which names what stays by hand and, under `asf` after an `.asf.yaml` change, the commits@ check.
  Stdout lists the files and, per measure, `notes` and `manual`.
- **Writes.** Only with `--write`, only regular files under the checkout, never through a symbolic link.
- **Parameters.** `--owners` takes `@user`, `@org/team` or an address; a refused owner, repository, digest or answer time exits `2`.

The tests apply the recipes to the `weak` fixture and run the file checks on the result: every recipe measure passes, except the parts that stay by hand.

## Settings changes

`repo-hardening-apply-settings` turns the measures of a summary whose route is a settings change into an ordered list of vetted writes (`self-admin`), INFRA ticket texts (`asf`) or request texts for the repository or organisation admins (`delegated`), and verifies each write once the skill has read it back.
It reads the file `repo-hardening-report --out` wrote, starts no process and makes no network call.

```bash
uv run --project tools/repo-hardening repo-hardening-apply-settings plan \
  --summary <scratch>/hardening-summary.json --workspace <workspace> --out <scratch>/hardening-settings-plan.json
uv run --project tools/repo-hardening repo-hardening-apply-settings verify \
  --plan <scratch>/hardening-settings-plan.json --step 1 --reads <workspace>/saved [--created-id <id>]
```

- **`plan` under `self-admin`.** The GAP measures whose route goes through the API, in the summary's listing order, become numbered steps.
  Each step holds the exact write command line, `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller repo-hardening-apply <op> <args>`, and the read-back command line, `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller repo-hardening-apply --save hardening-<plan id>-step-NN-after.json <read-op> <args>`, with the values it must show.
  Most steps also carry a read of the same setting before the write (`hardening-<plan id>-step-NN-before.json`).
  The plan id is random per plan, so a read saved for an earlier plan is never taken for this one.
  Only the writes of the grant are emitted (`apply_settings.APPLY_WRITES`, never `environment-put`), and a test keeps the list equal to the grant in the vetted-ops README.
  A step two measures share (the token setting of H-WF-01 and H-WF-14) is listed once.
  Rulesets are created `active` with no bypass actor; each document is written to `<workspace>/hardening-settings/` and shown in full.
  `--workspace` is the vetted-ops workspace exactly as the policy names it, because `ruleset-create` reads its document only from there.
  A ruleset's read-back names `<created-id>`, which the skill replaces with the id the create command printed.
  A measure the grant has no write for (secrets, environments, deploy keys, the fork approval policy, immutable releases, code scanning), or one that needs an input not given (`--release-tag` for H-BR-07, `--required-check` for H-BR-04), is listed under "By hand" with the place to change it.
  `--release-branch` adds release branches to the H-BR-03 ruleset, and auto-merge (H-RL-06) is planned only when H-BR-04 passes.
  `--out` is required here: `verify` reads the plan from it.
- **`verify`.** Compares the saved read-back of one step with the step's expected values and prints the before, expected and actual values.
  It exits `0` when they match, `1` when they differ, `3` when the read-back was not saved (the read failed or did not run), and `2` on an input error.
  A save older than the plan file counts as not saved.
  A ruleset step needs `--created-id`; the read-back must be that ruleset, active, with no bypass actor, the same `ref_name` include and exclude sets, the same rule types and every parameter the document sets.
  The plan records the SHA-256 of each ruleset document: `verify --before-write`, run just before the write, exits `1` when the document changed after the plan or is gone.
  A successful `ruleset-create` removes the document from the workspace, so after the write only a still-present document is hashed again.
  `dependabot-alerts-status` saves nothing when the alerts are off, so for H-DP-04 a saved read-back means on.
- **`plan` under `asf`.** One INFRA ticket per measure group (branch and tag rules, Actions settings, secrets and environments, repository features, release settings) for the GAP and UNKNOWN measures whose route is an INFRA ticket.
  Each is a Jira summary line and a description from [`templates/infra-ticket.tmpl`](src/repo_hardening/templates/infra-ticket.tmpl), with the UNKNOWN measures as "please confirm" lines.
- **`plan` under `delegated`.** One request per recipient and measure group, from [`templates/admin-request.tmpl`](src/repo_hardening/templates/admin-request.tmpl), with `--admin-contact` as the channel.
  These texts name no ASF system; a test checks every change text and rendered request.

The command writes nothing to GitHub and sends nothing: the skill runs each write and read itself, one command at a time, so each write goes through the user's permission prompt.

## Cloud audit step

`repo-hardening-cloud` is the audit's cloud step ([`cloud_audit.py`](src/repo_hardening/cloud_audit.py)).
It runs the AWS, Google Cloud and Azure adapters over a replay runner that serves reads saved earlier.
Its subcommands:

- `plan --provider <p> --scope <id> --config <file> --saved-dir <dir> --repo <owner/name> --out <file> [--vetted-ops-policy <file>] [--not-before <time>]` writes the reads the adapter still needs, as a plan for `vetted-op-cloud batch`.
  Exit 0 means the plan is complete, 10 means reads are needed, and 11 means the plan did not converge: the round limit was reached, or a round answered none of the reads asked for.
  Its summary counts the plan's reads per operation under `operations`, so the maintainer sees what the batch will read before confirming it.
- `evaluate --selection <file> --config <file> --saved-dir <dir> --repo <owner/name> [--project-root <dir>] --out <file> [--vetted-ops-policy <file>] [--not-before <time>]` runs the adapter and `evaluate_cloud` over the saved reads of every configured provider and scope and writes the result records with `source: cloud`.
  It exits 12 with `needs: cloud-answer` and writes nothing while the configuration does not say whether CI uses a cloud.
  A read still missing when the plan loop stopped (`plan` exit 11) reads `not read: the read plan did not converge (<op>)`; one the loop has not reached yet reads `not read: <op>`.
  Under `cloud: none`, the cloud rows read `nothing to check: no cloud provider`, unless a workflow logs in to a cloud, which makes them UNKNOWN.
  A login to a provider the configuration does not list is printed under `notes` and leaves the configured providers' rows alone.
- `suggest --provider <p> --config <file> [--project-root <dir>]` prints a draft `config_block`, the vetted-ops `policy_table`, the `grant` the audit needs and the `missing` keys, from the workflows' login steps.
  It writes nothing: the operator edits the vetted-ops policy.

A read that was never saved, or that failed, is `Unknown` with its reason; the identities, environments and timeouts that a workflow names with an expression stay unknown.

Both `plan` and `evaluate` take two optional bounds; without them they behave as before.

- `--vetted-ops-policy <file>` reads the vetted-ops policy, read only, and plans no read it would refuse: an operation not granted to `repo-hardening-audit`, a scope it does not list, or a storage target or Key Vault outside `[cloud.<p>] buckets`, `storage_accounts` or `key_vaults`.
  Such a read is `Unknown` naming the policy line, as `<op> <target>: not listed in [cloud.<p>] <key>` or `<op>: not granted to repo-hardening-audit in [callers]`, so one target found at run time (a trail's log bucket, a diagnostic setting's storage account) no longer refuses the whole batch.
  A named file that does not exist is looked for where vetted-ops looks (the committed `.apache-magpie-overrides/tools/vetted-ops/config.toml` under the working directory, then the personal layer); with no policy anywhere nothing is filtered and `warnings` says so, while a file that exists but cannot be read or parsed is an error.
  Both summaries list under `warnings` each catalogue read of the provider the caller is not granted.
- `--not-before <time>`, an ISO 8601 time with a UTC offset (the audit run's start), ignores the saved rounds last written before it, so the rounds of an earlier run never count as this run's reads.
  A time more than five minutes ahead of the clock is refused, since it would ignore every round of this run.

`repo-health-config hardening` reports `cloud_state` (`unanswered`, `none` or `providers`) and warns when a configured provider differs from the vetted-ops policy (`--vetted-ops-policy`); for storage targets and Key Vaults it warns only about one the configuration lists and the policy lacks, since the policy may list more, such as the trail's log bucket.

## Cloud drafts

`repo-hardening-apply-cloud` drafts Terraform or OpenTofu changes for the H-CL GAP measures of a summary, for one provider (`aws`, `gcp` or `azure`) and one tool (`terraform` or `opentofu`).
The recipes live in [`plugins/magpie-repo-health/skills/hardening-apply/recipes/cloud/`](https://github.com/apache/magpie/blob/main/plugins/magpie-repo-health/skills/hardening-apply/recipes/cloud), one Markdown file per provider, with one section per measure and layer.
It reads the summary `repo-hardening-report --out` wrote, starts no process, makes no network call and never runs `plan` or `apply`.

```bash
uv run --project tools/repo-hardening repo-hardening-apply-cloud plan \
  --summary <scratch>/hardening-summary.json --provider aws --tool opentofu \
  --drafts-dir <workspace>/hardening-cloud --out <scratch>/hardening-cloud-plan.json
```

- **Selection.** Every H-CL GAP row of the summary becomes its provider recipes; `--measure` narrows the choice. PASS, UNKNOWN and non-H-CL rows get no draft, and a selection with no GAP exits `2`.
- **Layers and apply order.** Each draft is marked `access` or `workload` and numbered in apply order: every access layer draft comes before every workload layer draft. H-CL-06 and H-CL-09 carry drafts for both layers. The JSON plan and `pr-body.md` group the drafts by layer and state that an administrator applies the access layer through single sign-on before the workflow change that relies on them, while the reviewed plan-and-apply workflow applies the workload layer.
- **Drafts.** `--drafts-dir` receives each draft at its repository-relative target path with the Apache licence header, plus `paths.txt`, `commit-message.txt`, `pr-body.md` and, with `--out`, the JSON plan of schema 1 with each draft's source recipe and SHA-256.
  `--access-path` and `--workload-path` rewrite the default `cloud/access` and `cloud/workload` targets to the adopter's configured paths; workflow targets such as `.github/workflows/h-cl-12-drift.yml` keep their path.
- **Recipe files.** A recipe section names its `Layer`, `Target` and `Format` (`hcl` or `yaml`), carries notes and one fenced code block. The parser refuses an unknown measure or layer, an unsafe target path, mismatched fence language, duplicate targets and an empty code block or notes.
- **No execution.** The tool contains no process launch, runs neither `terraform` nor `tofu`, and applies neither layer. After a review, the maintainer or workflow applies the access layer first and the workload layer through the reviewed workflow.

The tests check every provider covers H-CL-01 to H-CL-15 and that every GAP in the shared cloud conformance scenarios produces its draft in access-before-workload order, while the all-PASS and permission-error scenarios produce none.

## Publish drafts

`repo-hardening-apply-publish` drafts trusted publishing from signed release tags for the H-RL-08 to H-RL-13 GAP measures of a summary ([design](https://github.com/apache/magpie/blob/main/docs/designs/2026-12-20-trusted-publishing-hardening.md)).
The recipes live in [`plugins/magpie-repo-health/skills/hardening-apply/recipes/publish/`](https://github.com/apache/magpie/blob/main/plugins/magpie-repo-health/skills/hardening-apply/recipes/publish), one Markdown file per registry (PyPI first), and name the whole-file templates in [`templates/publish/`](https://github.com/apache/magpie/blob/main/plugins/magpie-repo-health/skills/hardening-apply/templates/publish).
It starts no process, makes no network call and changes no setting.

```bash
uv run --project tools/repo-hardening repo-hardening-apply-publish plan \
  --summary <scratch>/hardening-summary.json --repository example/project \
  --keys-url https://downloads.example.org/project/KEYS --build-command 'uv build' \
  --tag-regex '^v[0-9]+\.[0-9]+\.[0-9]+(rc[0-9]+)?$' --release-tag 'v*' \
  --voted-url 'https://downloads.example.org/project/{tag}' --reviewer alice --reviewer bob \
  --drafts-dir <workspace>/hardening-publish --out <scratch>/hardening-publish-plan.json
```

- **Workflows.** `start-<name>-publish.yml` runs on the default branch, checks the tag name, its signature against KEYS and that it is on the default branch, and starts `publish-<name>.yml` on the tag with its run id.
  The upload workflow checks that run, builds from the tag in a job with no registry identity, compares a final release byte for byte with the voted files after checking their signatures and checksums, attests provenance and an SBOM, and uploads from the only job with `id-token: write`, in the protected environment, after refusing an approval by whoever started the publish.
  Release candidates are built once and uploaded under their candidate version; `dry_run` (on by default) stops before the upload.
- **Inputs.** Every value that lands in a workflow is checked first: https URLs without quotes or expansions, a one-line build command without workflow expressions, tag and candidate regular expressions safe after `=~`, two to six reviewer logins, tag patterns, a relative dist directory. An unusable value exits `2` with `error`.
- **Settings, per profile.** `asf`: `asf-yaml-fragment.yml` (the environment with user reviewers, `prevent_self_review`, tag deployment policies, and a no-bypass ruleset blocking tag update and deletion) and `infra-ticket.md` for the release-managers team and the tag-creation ruleset, which names a team and so stays out of `.asf.yaml` (H-ASF-01).
  `self-admin`: `settings-steps.md`; the no-bypass ruleset is H-RL-08's recipe in `repo-hardening-apply-settings` (shared with H-BR-07), and the environment, the team and the creation ruleset are by hand, as no grant creates an environment or a team bypass.
  `delegated`: `admin-request.md`.
- **Package owners.** `owner-steps.md`, for every profile: the publisher to register on each package given with `--package` (also written to `packages.txt`), the [registration script](../../plugins/magpie-repo-health/skills/hardening-apply/scripts/configure_pypi_trusted_publishers.py) that fills in PyPI's form per package in the owner's own browser session, and, after the first trusted upload, the retirement of the stored token named with `--token-secret`: `infra-token-ticket.md` under `asf`, `admin-token-request.md` under `delegated`, by hand under `self-admin`.
- **Drafts.** `paths.txt` (the workflows, and `.asf.yaml` under `asf`), `commit-message.txt`, `pr-body.md` (dry run first, then publisher registration, settings and token removal) and, with `--out`, the JSON plan of schema 1.
- **No voted files.** Without `--voted-url` the compare step is left out and H-RL-13 stays a GAP; a project that does not vote on its artefacts opts out of it.

The tests write the rendered workflows into a checkout and run the audit's file checks on them, run the API checks of H-RL-08 and H-RL-11 on the settings the drafts describe, check every action is pinned by SHA with a version comment, and run zizmor offline when it is installed.
