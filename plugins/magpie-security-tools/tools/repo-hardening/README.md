<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [repo-hardening](#repo-hardening)
  - [Prerequisites](#prerequisites)
  - [The catalogue](#the-catalogue)
  - [The validator](#the-validator)
  - [Profile and measure selection](#profile-and-measure-selection)
  - [File checks](#file-checks)
  - [API checks](#api-checks)
  - [Results, summary and state](#results-summary-and-state)
  - [Settings changes](#settings-changes)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# repo-hardening

**Capability:** substrate:analytics

**Harness:** agnostic

The repository-hardening catalogue as data, the validator that keeps it consistent, and the selection of the management profile and the measures for one audit run.
The catalogue holds one entry per measure of the
[repository hardening design](https://github.com/apache/magpie/blob/main/docs/designs/2026-12-12-repo-hardening.md#catalogue),
and the `repo-hardening-audit` and `repo-hardening-apply` skills of the repo-health family read it.

## Prerequisites

- **Runtime:** Python 3.14+ run via `uv`; standard library only (the catalogue is TOML, read with `tomllib`).
- **CLIs:** None beyond the runtime.
- **Credentials / auth:** None.
- **Network:** Runs fully offline on the local catalogue file and the project's config layers; the admin check and the GitHub settings are read by the caller through vetted ops and passed in as files.

## The catalogue

[`src/repo_hardening/catalogue.toml`](src/repo_hardening/catalogue.toml) has one `[[measure]]` table per measure.
It is TOML rather than YAML so that the package stays on the standard library.

| Field | Meaning |
|---|---|
| `id` | `H-<CATEGORY>-<NN>`, stable and never reused |
| `category` | The ID prefix: `BR`, `WF`, `SC`, `CL`, `DP`, `RL`, `CC`, `MN` or `ASF` |
| `title` | What the measure does, in one line |
| `check_kind` | List of `R` (repository files), `A` (GitHub API), `E` (external system) |
| `needs_admin` | `true` when the check reads a setting that only an admin can read |
| `applies_to` | `all`, or `asf` for the `H-ASF-*` measures |
| `default_priority` | `high`, `medium` or `low` |
| `detect` | What the check reads |
| `zizmor_audits` | zizmor audits that cover the measure |
| `routes` | `asf`, `self-admin` and `delegated`: how the change is made under each management model |
| `origin` | Where the measure comes from |

An `asf` measure has only the `asf` route.
A measure that applies to all repositories names no ASF-only system outside `routes.asf`.

## The validator

```bash
uv run --project tools/repo-hardening repo-hardening-catalogue-validate
uv run --project tools/repo-hardening repo-hardening-catalogue-validate path/to/catalogue.toml --pages-dir path/to/checks
```

It refuses:

- duplicate IDs, and IDs that do not match `^H-(BR|WF|SC|CL|DP|RL|CC|MN|ASF)-\d{2}$`;
- a `category` that differs from the ID prefix;
- missing or unknown fields, and fields of the wrong type;
- `check_kind`, `applies_to` or `default_priority` values outside the lists above;
- zizmor audit names that are not in the allowlist kept in the validator (`ZIZMOR_AUDITS`);
- `applies_to = "asf"` on an ID other than `H-ASF-*`, and the reverse;
- missing routes;
- ASF wording (`.asf.yaml`, INFRA, ATR, Boxer, Apache, ASF, `apache.org`, `commits@`, `private@`) in an `applies_to = "all"` measure outside `routes.asf`.

With `--pages-dir DIR` it also requires a page `DIR/<ID>.md` for every measure; the check is off by default.

The same checks are importable: `repo_hardening.validate(path, pages_dir=None)` returns the list of problems, empty when the catalogue is valid, and `repo_hardening.measures()` returns the entries.

The `repo-hardening-catalogue` prek hook runs the validator on every change to this tool, and the tests under `tests/` run in the workspace test suite.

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
  Under the `asf` profile, H-ASF-03 also parses `.asf.yaml` with `yaml_subset.py` (YAML 1.1 booleans; anchors, aliases, tags and a second document are refused) and compares the `github` keys it declares (`protected_branches`, `rulesets` by name, `environments`, `pull_requests`, `enabled_merge_buttons`, `dependabot_alerts`) with the live settings; each difference is listed in the GAP evidence.
  Under other profiles `.asf.yaml` is never opened.
- **Output.** `--out` writes `{"schema": 1, "profile", "source": "api", "results": [{"id", "status", "evidence", "confirm"}]}` in catalogue order, `confirm` only for UNKNOWN.
  Stdout is a short summary with the count per status.

Secret checks see names only: the reads never return a value, and the variable reads are not used.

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
- Measures are listed by `priority_overrides` (1 first), then `default_priority`, then catalogue order.
- The summary has a table of PASS, GAP, UNKNOWN and OPTED-OUT counts per category, then per category the GAP and UNKNOWN rows (evidence, what to confirm, route) and the opted-out measures with their reason.
- The requests section lists the GAP and UNKNOWN measures whose route under the selected profile is a request to someone else (INFRA under `asf`, the repository or organisation admins under `delegated`), grouped by recipient, with `admin_contact` as the channel.
- The run is recorded in `repo-health-state.json` through [`setup_preflight/repo_health_state.py`](https://github.com/apache/magpie/blob/main/plugins/magpie-setup/skills/setup/setup_preflight/repo_health_state.py): `last_checked_at`, the catalogue version, the inputs fingerprint and the status per measure, from which the pre-flight suggestion counts the GAPs.
  The module is loaded from `plugins/magpie-setup/skills/setup` of the framework, or from `--preflight-dir`.
  A state file that does not load is left as it is, and the summary says so.

`--out FILE` writes the same summary as JSON: `counts`, `by_category`, `results` in listing order, `expired_opt_outs`, `requests`, `warnings` and `state`.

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
  Each step holds the exact write command line, `uvx --from ~/.claude/magpie/vetted-ops vetted-op --caller repo-hardening-apply <op> <args>`, and the read-back command line, `uvx --from ~/.claude/magpie/vetted-ops vetted-op-read --caller repo-hardening-apply --save hardening-<plan id>-step-NN-after.json <read-op> <args>`, with the values it must show.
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
