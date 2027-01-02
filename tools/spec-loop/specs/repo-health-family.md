<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Repo-health audits
status: experimental
kind: feature
mode: Triage
source: >
  MISSION.md § Technical scope (Triage). triage-mode.md Known Gaps
  ("Repo-health audits are a one-off with no family around them;
  ci-runner-audit is a standalone read-only audit"). Family design in
  docs/repo-health/README.md. ci-runner-audit is the first shipped member.
acceptance:
  - Every repo-health skill is read-only or proposes-then-confirms; none
    modifies workflow files, runner configs, or dependency files without
    human confirmation.
  - ci-runner-audit validates under skill-and-tool-validate and ships an
    eval suite.
  - docs/modes.md Agentic Triage table lists each shipped repo-health skill.
---

# Repo-health audits

## What it does

Surface repository-level health signals a maintainer would otherwise detect
by hand: obsolete runner labels, Actions workflow security vulnerabilities,
stale or vulnerable dependencies, license/NOTICE compliance drift, and
flaky-test patterns. Every skill in the family produces a structured report
and proposes remedies for human review; no skill applies a change without
explicit maintainer confirmation.

The family extends the Agentic Triage mode's classify-and-propose discipline to
repository maintenance. The canonical sequence is: fetch a bounded snapshot
of the target artefacts → classify each against a rule set → present a
grouped, prioritised report → wait for confirmation before any write.

## Where it lives

- Plugin: `plugins/magpie-repo-health/`, the repo-health family, with its docs in `docs/repo-health/`; every skill under its `skills/`, and each skill's eval suite, maps here.
  Its docs, plugin description and setup guide name the family *Repository health*, the plugin's own name (#3049).
- Skills (six shipped): `ci-runner-audit` (obsolete GitHub-hosted runner
  labels and macOS architecture mismatches), `workflow-security-audit`
  (zizmor-backed Actions security findings — injection, excessive
  permissions, unpinned external actions, fork-secret leaks),
  `dependency-vulnerability-audit` (known-vulnerable / outdated dependencies),
  `license-compliance-audit` (LICENSE presence, NOTICE completeness, and
  SPDX-header consistency), and `flaky-test-triage` (per-job failure-rate
  analysis over CI run history, separating intermittent from
  deterministic failures). Each reads across one repo, an explicit set,
  one Apache project's repos, or the full Apache GitHub org, is read-only
  (no workflow file, manifest, lock file, source file, or test is
  modified), and ships `mode: Triage` + `experimental` with an eval suite.
- Seventh member, not an audit: `audit-finding-fix`
  (`plugins/magpie-repo-health/skills/audit-finding-fix/`) also carries
  `family: repo-health` and ships in the family plugin, but it is a
  `mode: Drafting` / `capability:fix` skill that drafts fixes for the
  findings a non-security audit tool reports.
  Its contract lives in [`drafting-mode.md`](drafting-mode.md); the
  read-only rules below cover the six audit skills only.
- Sixth skill: `dependency-license-audit` (resolves the license
  of every direct and transitive dependency, classifies each against the
  project's license policy, and reports incompatible or unknown-license
  dependencies). This closes a gap the existing pair leaves open:
  `license-compliance-audit` covers only the project's own LICENSE, NOTICE,
  and SPDX headers (and excludes vendored code), while `dependency-vulnerability-audit`
  checks dependencies for known vulnerabilities, not license terms. Before
  it, no shipped skill audited the license of the dependency tree. It
  reuses `dependency-vulnerability-audit`'s manager detection, resolves each dependency's
  declared license from ecosystem metadata (`pip-licenses` / PyPI,
  `license-checker` for npm, `cargo-deny` / `cargo license` for Rust, or
  `trivy` license scanning for multi-language), and classifies each result
  against a configured policy. For ASF adopters the default policy applies
  the three-category model: category A allowed, category B allowed in
  binary/convenience-binary form only (not in source releases), category X
  forbidden. Read-only; it proposes remediation (replace, remove, or
  request a relicense) and never edits a manifest or lock file. Ships
  `mode: Triage` + `experimental` with an eval suite.
- Eighth skill: `workflow-optimization` (reviews one repository's
  workflows and seven days of run history against the ASF Infra page
  *Optimizing GitHub Actions workflows*, its source of truth, and produces a
  prioritised plan to cut runner use: duplicate triggers, job consolidation,
  scheduled canaries, timeouts, `ubuntu-slim`, Dependabot noise). Read-only;
  ships `mode: Triage` + `experimental` with an eval suite.
  The checks live in `workflow-optimization/checks.md`, tiered `P0` (broken
  or about to break) to `P3` (needs community agreement); they include a
  required check that a failed or cancelled dependency leaves skipped
  (`P0-skipped-gate`, remedied by one `if: always()` umbrella job as the only
  required context), cache entries that never restore (`P2-cache-miss`), and
  per-run `apt-get` installs (`P2-apt-install`) (#1783).
  They also include required up-to-date branches (`P1-strict-checks`, reported only with evidence of cost, and not under a merge queue), full CI on every push to a release branch that lands changes in bursts (`P1-push-release`), pull request runs that continue after the merge (`P2-merged-runs`), and many backport pull requests on one release branch (`P3-backport-batch`, which proposes one sync pull request a committer fast-forwards to).
  A `strict` or merge-queue setting that neither `.asf.yaml` nor a ruleset gives is reported as unknown, not off (#3693).
  `scripts/summarize_runs.py` summarises the run and job TSVs fetched in
  Step 1; the skill runs it from its
  `<framework>/plugins/magpie-repo-health/skills/workflow-optimization/scripts/`
  copy, which `magpie-security-tools` bundles, because the plugin cache a
  marketplace install uses is unreadable from the sandbox (#2522).
  A job skipped by its `if:` is listed as `skipped` and left out of the job
  count, the median and the short-job count (#3510).
  The GitHub Actions Policy, `.asf.yaml` and `creation_cap` checks
  run only when `project.md` declares `organization: ASF`.
- Ninth skill: `repo-hardening-audit` (checks how a repository is set up
  against the repository-hardening catalogue; see
  [repo-hardening.md](repo-hardening.md)). Read-only, `mode: Triage`,
  `experimental`, invoked as `hardening-audit` (`repo-hardening-audit` is its
  caller and eval-suite ID). It picks the management profile on every run and filters
  the catalogue by `applies_to` through `repo-hardening-select`
  (`tools/repo-hardening/`), then runs the file and API checks and the combined report;
  it does not run the cloud adapters yet.
  Under every profile it proposes the live release branches with `repo-hardening-branches plan`
  (head commit at most a year old; the default branch is always covered and never asked about),
  the maintainer confirms the list, `repo-hardening-select --release-branch` records it as `release_branches` (carried into the summary and the `hardening_branches` block of the state file, which the next audit's `plan --from-state` reads),
  and the file checks read each confirmed branch's workflow files through `--branch-root`; a saved branch that vanished is dropped with a note
  ([design](../../../docs/designs/2026-12-30-pin-release-branches.md)).
  Under `asf` it saves the `asf-allowlist` and `asf-allowlist-issues` reads for H-ASF-06 and, once H-ASF-06 passes,
  shows each drafted comment for a sub-issue of `apache/infrastructure-actions#666` and posts it with the vetted
  `asf-allowlist-report` write only on the maintainer's yes.
  Only when that operation is unavailable (unknown, or not granted) does it hand over a `gh issue comment` command for the maintainer's own terminal; never after a no, and never after the operation refuses the issue or the body.
  A confirmed branch whose files were not read leaves H-WF-02 and H-ASF-06 UNKNOWN, so no comment is drafted;
  the report replaces the recorded branch list only when the selection says the branches were confirmed in that run (`release_branches_confirmed`).
  `plan` lists a branch whose name is not a plain ref under `unreadable` only, so the skill never puts such a name into a command.
  `plan` says `settled: false` when a `branch-heads` read failed or is not granted (`--not-granted`, one line naming the grant), carries the earlier branches it could not verify under `unverified`, and the skill passes `--branches-confirmed` only on a settled plan, so a failed read never erases the recorded list.
  Under `asf` the default branch's workflow files are read from upstream too, and `repo-hardening-check-files --default-branch <name> --branch-root <name>=<dir>` makes H-ASF-06 judge that copy (every other check reads the checkout);
  without it H-ASF-06 judges the checkout and drafts no comment.
  A branch directory with any file unread carries `.magpie-incomplete`, and the file checks treat it as a branch not read, so it never passes.
  The comment names the default branch by name, skips closed sub-issues, and carries a workflow's version comment only when it reads as a version; why nothing was drafted goes in `asf_report_notes`, outside the length-capped evidence, whatever the status.
- Tenth skill: `repo-hardening-apply` (turns the GAP measures of a
  `repo-hardening-audit` summary into file changes through the recipes of
  `repo-hardening-apply-files`; see [repo-hardening.md](repo-hardening.md)).
  `mode: Drafting`, `experimental`, invoked as `hardening-apply`. It commits locally through
  `vetted-op-git` after the user approves the diff and drafts the PR for the
  user to confirm; its settings step (under `self-admin`) and cloud drafts have shipped.
  For each confirmed release branch it plans H-WF-02 alone (`--branch` with `--default-branch`, `--allowlist` under `asf`),
  commits in a worktree at that branch's head, and opens one pull request per branch with `gh pr create --web --base <branch>`,
  each confirmed on its own; the `target-branch` blocks for those branches go into the default-branch `dependabot.yml` change, and a Renovate configuration is never edited.
  H-WF-02 planned on the default branch with release branches always brings H-DP-01 with it, even when only H-WF-02 was asked for; under Renovate the branches it leaves out are `manual` items.
  Before a release branch no update bot will cover (the default-branch change declined, or Renovate leaving it out), the skill says its pins will not be kept current and asks whether to go on.
- Skill `repo-hardening-guide` (a paced, resumable walk through hardening;
  see [repo-hardening.md](repo-hardening.md)).
  `mode: Triage`, `experimental`, invoked as `hardening-guide`.
  It asks how much explanation the maintainer wants, runs the audit's configuration, profile and project-type steps, plans the open measures within the target level by priority,
  and walks them one at a time, handing each chosen measure to `hardening-apply`.
  It runs the audit's release-branch step and offers *Change the branches* at the plan question.
  It changes nothing itself and can be paused at any question; the session is kept in the repo-health state file by `repo-hardening-guide`.
  Docs: `docs/repo-health/hardening-guide.md`.
- Design docs: `docs/repo-health/README.md` — family overview and the
  adopter contract, including the hardening skills, the `repo_health.hardening` block and the `.asf.yaml` routes (#3069);
  `docs/repo-health/hardening-levels.md`, `docs/repo-health/hardening-guide.md` and `docs/repo-health/cloud-login.md` for hardening;
  `docs/repo-health/install.md` (*Install & first runs*)
  — the `/plugin install` line, the generated *Before the first run* config
  table, *Works well with* and *Try these first*.
- Adopter config: `plugins/magpie-setup/templates/repo-health-config.md`
  (shipped inside the `magpie-setup` plugin) —
  per-skill switches, read by the skills that declare it in `requires_config`:
  `repo_health.ci_runner_audit` (`deprecated_runner_labels`, each passed to the scanner as `--retired-label` on top of the built-in list, and `extra_repos`), zizmor rule classes, `dependency-license-audit`'s `managers`, `license-compliance-audit`'s `required_spdx_expression`, `source_paths` and `skip_paths` (`--declared-spdx` overrides the expression for one run), and the flaky-test window (#2918).
  Audits write their intermediate files to the session scratch directory (`<scratch>`), never `/tmp`.

## Behaviour & contract

- **Read-only by default.** The core loop of every repo-health skill is
  read → classify → present. State changes (filing a tracking issue,
  opening an update PR) are explicit proposals the maintainer confirms;
  no skill performs an unconfirmed write to the upstream repo, the
  tracker, or any config file.
- **Point-in-time snapshot.** Each run produces a bounded audit report —
  not a continuous monitor. Re-runs extend or replace the snapshot;
  no incremental state is persisted between runs.
- **Authenticated read only.** Skills use `gh api` (read-scoped) for
  private repos; no write OAuth scopes are requested or used.
  `license-compliance-audit` reads a GitHub repository only through the vetted reads
  `repo-view`, `repo-tree` and `repo-file`, which target the policy's upstream repository;
  any other repository is cloned and audited as a local checkout.
- **One skill, one rule family.** Each candidate skill targets a distinct
  maintenance concern (runner labels, workflow security, dependency
  freshness, license compliance, test stability). Skills do not share
  intermediate state, so each runs independently.
- **A failed scan is never a clean result.** `workflow-security-audit`
  keeps zizmor's error output visible; a repository whose scan exits with
  an unexpected non-zero status is listed as a scan failure with that
  output, never reported as having no findings.
  For several repositories or a whole org, zizmor scans up to 50
  repositories per invocation (the org's repository list comes from one
  plain `gh api` call), and each finding's location names its repository
  so the report still groups per repository (#1443).
  Exit codes 11–14 mean findings and are expected; any other non-zero
  exit does not say which repository failed, so that batch is re-run one
  repository per invocation.
  A repository whose own run exits outside 0 and 11–14, or that the
  batch's stderr names in a collection warning, is the scan failure
  listed in the report.
- **`pull_request_target` is always a finding.** `workflow-security-audit` reports every workflow with a `pull_request_target` trigger as a high-severity `fork-secrets` finding, even with no checkout, no secrets and `permissions: {}` (#2870).
  The only remedy it proposes is removing the trigger: `pull_request` for the untrusted part, plus a separate `workflow_run` workflow that never runs the pull request's code; it never proposes a hardened or guarded `pull_request_target`.
  Adopter rule narrowing cannot hide it: when `--min-confidence high` or a disabled `dangerous-triggers` would drop it, the skill runs `dangerous-triggers` in a second pass and says so in the report.
- **No `gh` inside command substitution.** `workflow-security-audit` never
  passes `--gh-token "$(gh auth token)"` to zizmor: under the secure setup
  a `gh` inside `$(…)` stays sandboxed and cannot read its credentials.
  zizmor reads its token from `GH_TOKEN`, `GITHUB_TOKEN` or
  `ZIZMOR_GITHUB_TOKEN`; with none set, the skill scans a shallow clone
  made by a plain `gh repo clone`, or asks the user to run the remote scan
  from their own terminal (#1453).

## Out of scope

- **Applying changes.** Updating a workflow file, opening a dependency-bump
  PR, or correcting a license header are maintainer actions. Skills propose;
  humans act.
- **Continuous monitoring.** That is a CI / GitHub Actions job responsibility.
  Each skill run is a triggered, bounded audit.
- **Agentic Autonomous of housekeeping changes.** Runner-label fixes and NOTICE
  updates are eligible for Agentic Autonomous only once that mode is on; the
  repo-health skills never trigger a merge autonomously.
- **Security-class vulnerabilities.** CVE-rated dependency issues flow
  through the security-issue lifecycle
  ([security-issue-lifecycle.md](security-issue-lifecycle.md)); the
  `dependency-vulnerability-audit` candidate handles non-CVE dependency hygiene.

## Acceptance criteria

1. Every repo-health skill is read-only or proposes-then-confirms; no skill
   modifies workflow files, dependency manifests, or source files without
   human confirmation.
2. `ci-runner-audit` validates under `skill-and-tool-validate` and ships an
   eval suite under `tools/skill-evals/evals/ci-runner-audit/`.
3. `docs/modes.md` Agentic Triage table carries each shipped repo-health skill.

## Validation

```bash
test -f .agents/skills/magpie-ci-runner-audit/SKILL.md
test -f .agents/skills/magpie-workflow-security-audit/SKILL.md
test -f .agents/skills/magpie-dependency-vulnerability-audit/SKILL.md
test -f .agents/skills/magpie-license-compliance-audit/SKILL.md
test -f .agents/skills/magpie-flaky-test-triage/SKILL.md
test -f .agents/skills/magpie-workflow-optimization/SKILL.md
test -f .agents/skills/magpie-repo-hardening-audit/SKILL.md
test -f .agents/skills/magpie-repo-hardening-apply/SKILL.md
uv run --project tools/skill-and-tool-validator --group dev skill-and-tool-validate
```

## Known gaps

- **Six audit skills deep — feature-complete.** `ci-runner-audit`,
  `workflow-security-audit`, `dependency-vulnerability-audit`, `license-compliance-audit`,
  `flaky-test-triage`, and `dependency-license-audit` have all shipped
  (read-only, `experimental`, each with an eval suite). No further candidate
  skills remain designed; the family is complete pending adopter-pilot
  evaluation.
- **Adopter-config scaffold exists.** `plugins/magpie-setup/templates/repo-health-config.md`
  covers the six audit skills and the `hardening` block (not `audit-finding-fix` or
  `workflow-optimization`); adopters copy it into their `<project-config>/`
  and fill in the relevant keys, and `setup adopt` walks the `hardening` block when it adds the family
  ([adoption-and-setup.md](adoption-and-setup.md)).
- **No adopter pilot has run any family skill end-to-end.** All
  shipped skills (the six audits, `audit-finding-fix`,
  `workflow-optimization`, `repo-hardening-audit`, `repo-hardening-apply` and `repo-hardening-guide`) are `experimental` in `docs/modes.md`; behaviour may change as cross-org run
  volumes expose edge cases in classification, runner-label handling, and
  dependency-manager detection.
