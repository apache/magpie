<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Trusted publishing from a signed tag, in repository hardening](#trusted-publishing-from-a-signed-tag-in-repository-hardening)
  - [Problem](#problem)
  - [Decision](#decision)
  - [The pattern](#the-pattern)
  - [Measures](#measures)
  - [What apply generates](#what-apply-generates)
    - [Registering trusted publishers](#registering-trusted-publishers)
  - [Guardrails](#guardrails)
  - [Alternatives](#alternatives)
  - [Named teams in `.asf.yaml` (under discussion)](#named-teams-in-asfyaml-under-discussion)
  - [Decided](#decided)
  - [Open questions](#open-questions)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Trusted publishing from a signed tag, in repository hardening

**Status:** built for PyPI: the audit measures (apache/magpie#3184), the workflow and settings drafts (apache/magpie#3185), and the package-owner steps with the registration script; other registries are not built. Part of the repository-hardening umbrella issue apache/magpie#2885.
**Family:** repo-health.
**Spec:** [`repo-hardening`](../../tools/spec-loop/specs/repo-hardening.md).
**Builds on:** [Repository hardening in the repo-health family](2026-12-12-repo-hardening.md).

## Problem

H-RL-01 asks whether a package registry accepts trusted publishing and whether long-lived tokens are gone.
It is an external check: the audit cannot see it, and `hardening-apply` has nothing to offer a project that answers "no".
Moving a project to trusted publishing takes days of work that every project repeats:
writing the workflows, setting up the protected environment, registering a trusted publisher for each package, and getting the old tokens removed.

Trusted publishing on its own also proves less than it seems.
It proves that *some* run of *some* workflow in the repository uploaded the files.
It does not prove that the run built what the project voted on, that a second person agreed to the upload,
or that the tag it built from is the one the release manager signed.

Apache Airflow moved its provider packages to PyPI Trusted Publishing in December 2026 with a pattern that closes those gaps
([`start-providers-pypi-publish.yml`](https://github.com/apache/airflow/blob/main/.github/workflows/start-providers-pypi-publish.yml),
[`publish-providers-to-pypi.yml`](https://github.com/apache/airflow/blob/main/.github/workflows/publish-providers-to-pypi.yml),
[the release-manager steps](https://github.com/apache/airflow/blob/main/dev/README_RELEASE_PROVIDERS.md#publish-with-the-pypi-publish-workflow),
[the dev@tooling description](https://lists.apache.org/thread/xcfpxx7cdz94ssmbdwfymocb6vff5f7m)).
Most of it is not specific to Airflow or to PyPI.

## Decision

1. **Audit:** add release measures, one per property of the pattern, checked from the repository's files and its GitHub settings.
   The checks are registry-neutral: they look at the tag, the build, the workflow shape and the approval, not at the registry.
   H-RL-01 stays the registry-side check.
2. **Apply:** `hardening-apply` generates the setup for a registry from a recipe, PyPI first:
   the two workflows, the protected environment and the release-tag ruleset,
   the steps the package owners take in the registry, and the request to remove stored registry tokens.
3. **Inputs come from the release configuration** the release-management family already keeps
   (`keys_file_url`, `release_dist_url_template`, `project_dist_name`, `convenience_artefacts[].publish_channel`), asked for only when it is missing.

## The pattern

```text
release manager                    default branch               the signed tag
---------------                    --------------               --------------
signs and pushes tag  ───────────▶ start workflow (dispatch)
                                   · tag signature vs KEYS
                                   · tag commit on default branch
                                   · dispatches publish ──────▶ publish workflow
                                                                 build job (no secrets, no id-token)
                                                                 · checks the starter run
                                                                 · tag signature vs KEYS again
                                                                 · builds from the tag
                                                                 · final: fetches the voted files,
                                                                   verifies .asc and .sha512,
                                                                   compares byte for byte,
                                                                   keeps the voted files
                                                                 · SHA-256 manifest, artifact
                                                                 publish job
                                                                 · environment: reviewers, tag-only policy
                                                                 · refuses an approval by the starter
                                                                 · checks the manifest
                                                                 · id-token: write, OIDC upload
```

Why two workflows: the publish workflow runs on the tag, so the copy of it that runs is the one in the tag.
A tag cut from a branch where someone weakened the checks would run the weakened copy.
The start workflow runs on the default branch, which is reviewed, and refuses a tag whose commit is not on it.
The publish workflow then checks that a passed start run on the default branch dispatched it, naming the same tag and commit.
Approvers check that start run before approving.

Why the job checks the approver itself: `github-actions[bot]` dispatches every publish run,
so the environment's `prevent_self_review` never sees the release manager who started it.
The publish job reads the run's approvals and fails when the starter is among them.

Why reproducibility matters: the byte-for-byte compare only works when a build from the same tag gives the same bytes on any machine.
A release candidate published under a `-rcN` version has different bytes from the voted final, so it is built once, on the runner, and not compared.
For a final, three parties build the same bytes: the release manager, the voting PMC members, and the runner.
A tampered package would have to be produced identically by all of them.

## Measures

New measures in the H-RL category.
Titles, detection and routes use no ASF wording outside the `asf` route, as the catalogue requires;
"the project's published keys" and "the voted artefacts on the distribution site" stand in for `KEYS` and `dist.apache.org`.

| ID | Title | Kind | Priority | Overlaps |
|---|---|---|---|---|
| H-RL-08 | Publishing runs only from a release tag that only release managers can create and no one can move or delete | R, A | 2 | H-BR-07 covers any tag ruleset; this one ties the environment's tag policy and the publish trigger to a ruleset that covers that pattern and restricts creation |
| H-RL-09 | The publish workflow verifies the tag's signature against the project's published keys before it builds | R | 3 | H-RL-07 is about signing the artefacts, not the tag |
| H-RL-10 | Publishing is started from the default branch and the publish run checks that start | R | 4 | none |
| H-RL-11 | A second release manager approves each upload, and the job refuses an approval by whoever started it | R, A | 2 | H-SC-02 checks reviewers and `prevent_self_review`; this adds the in-job check that `prevent_self_review` cannot do |
| H-RL-12 | Only the upload job can request an identity token; building happens in a job with no secrets and no identity token | R | 2 | H-WF-07 separates build and publish; H-SC-03 covers workflow-level `id-token` for cloud login |
| H-RL-13 | A final release uploads the voted artefacts, after a fresh build from the tag matched them byte for byte | R | 4 | needs a reproducible build |

H-RL-08 through H-RL-12 apply to every repository with a publishing workflow (`ctx.publishing()`); a repository with none passes them.
H-RL-13 is a GAP wherever the comparison is missing; a project that does not vote on artefacts before publishing opts out of it, since a file check cannot tell whether it votes.

Detection, all from saved files and saved reads:

- **H-RL-08** — the publish job's `environment` has a deployment policy of `type: tag`,
  and active tag rulesets cover that pattern with `update` and `deletion` rules and no bypass,
  and with a `creation` rule whose only bypass is a team of release managers (`Context.rulesets("tag")`, `ref_matches`).
  The publish workflow is dispatched or triggered on a tag, never on a branch.
  GitHub rulesets cannot name single users as bypass actors, only teams, repository roles, apps and deploy keys,
  so restricting creation needs a release-managers team; where none exists the measure is a GAP that names it.
  The tag-signature check (H-RL-09) enforces the same thing inside the workflow: a tag signed by a key not in the project's published keys never builds.
- **H-RL-09** — before the build step, the job imports keys from a URL into a throwaway keyring and runs `git verify-tag` on `github.ref_name`.
- **H-RL-10** — a workflow on the default branch (`github.ref` check, `workflow_dispatch`) dispatches the publish workflow on the tag;
  the publish workflow reads the starter run through the Actions API and compares its path, branch, event and commit.
- **H-RL-11** — the publish job has an environment whose reviewers are set and `prevent_self_review` is on (read as in H-SC-02),
  and a step reads `actions/runs/<id>/approvals` and fails on the starter's login.
- **H-RL-12** — `id-token: write` only in the permissions of jobs with an upload step (`PUBLISH_ACTIONS`, `PUBLISH_RUN`), none at workflow level;
  the jobs that build have no `secrets.*` and no write permission.
- **H-RL-13** — a final-only step fetches `.asc` and `.sha512` files, verifies them, compares with `cmp` and replaces the build with the fetched files before upload.

The recipes below generate workflows that pass every one of these; the `hardened` test fixture gains them, the `weak` fixture fails them.

## What apply generates

A new `repo-hardening-apply-publish plan` command, modelled on `apply-cloud`:
recipes are Markdown, one file per registry (`recipes/publish/pypi.md`), one section per draft with `Target:`, `Format:` and notes;
whole-file templates live beside the cloud ones (`templates/publish/pypi/`).
It runs after the audit, for the H-RL-01 and H-RL-08 to H-RL-13 gaps.

| Draft | Profile | How it lands |
|---|---|---|
| `.github/workflows/start-<name>-publish.yml` | all | workflow PR |
| `.github/workflows/publish-<name>.yml` | all | workflow PR |
| environment: reviewers, `prevent_self_review`, tag deployment policy, `wait_timer: 0` | asf | `.asf.yaml` edit in the same PR |
| | self-admin | a by-hand step with the exact settings; `environment-put` stays ungranted, so Magpie never creates an environment that gates a registry identity |
| | delegated | request to the repository admins |
| release-tag rulesets: `update` and `deletion` with no bypass; `creation` with the release-managers team as the only bypass | asf | the `update` and `deletion` ruleset in `.asf.yaml` in the same PR; an INFRA ticket for the release-managers team and the `creation` ruleset, which names a team and so stays out of `.asf.yaml` (H-ASF-01) |
| | self-admin | `ruleset-create` (granted) for the `update` and `deletion` ruleset; the team and the `creation` ruleset by hand, as `ruleset-create` refuses a team bypass actor |
| | delegated | request to the repository admins |
| registry trusted-publisher entries | all | step list for the package owners: per package, owner, repository, workflow file name, environment; for many packages, the registration script below |
| retire stored registry tokens | asf | INFRA ticket naming the secrets, once the first trusted upload has worked |
| | self-admin, delegated | step list for the repository admins |

Template inputs, and where they come from:

| Input | Source |
|---|---|
| keys URL | `keys_file_url` (release config) |
| voted-files URL | `release_dist_url_template` and `project_dist_name`, release bucket |
| registry and packages | `convenience_artefacts[]` with `publish_channel: pypi` (release build) |
| build command | the artefact's `stage_command`; the template never guesses one |
| tag pattern | release build versioning; asked when absent |
| environment name | default `<registry>-publish`, asked |
| reviewers' GitHub logins | the user configuring the skills gives them (a hardening config key, at most six under `.asf.yaml`). For an ASF project with the mail archive available, the release managers of past `[VOTE]` and `[RESULT]` threads are proposed as candidates, mapped to GitHub logins where the person record has one; the user confirms each |

The templates take the Airflow workflows' structure and drop what is Airflow's own (Breeze, provider waves, the provider-id regex).
Every action is pinned by SHA, and the template tests the cloud templates already have apply to them:
placeholders documented, pins checked, zizmor offline, and each template passing the measures it is for.

The generated publish job uploads release candidates as well as finals.
A candidate is published under its `rcN` version, built once on the runner from the tag, and not compared, as its bytes differ from the voted final.
Build-provenance attestations (`actions/attest-build-provenance`, which H-RL-03 asks for) are on by default in the publish job, with `attestations: write` on that job only.

### Registering trusted publishers

PyPI has no API for adding a trusted publisher, so a project with many packages repeats a web form per package.
Magpie ships the browser-automation script Apache Airflow used for its 110 provider packages, generalised to take
the package list, the repository, the workflow file name and the environment from the generated plan.
The package owner runs it on their own machine, signs in to the registry themselves, and watches it fill each form;
it never sees the password, keeps only the browser profile the owner points it at (so a login lasts between runs), and the agent never runs it.
It reports, per package, whether the entry was added, already present, or refused.

The skill side is a new step in `hardening-apply`, shaped like the cloud drafts:
show every draft, the owner steps and the request texts, ask once whether to commit them on a branch,
and file or send nothing; the INFRA ticket and the owner steps are drafts the user takes on.
A dry run (`dry_run: true`, the default) is the first thing the PR body tells the release manager to do.

## Guardrails

- No registry credential is read, stored or asked for; the generated workflows have no `secrets.*` for the registry.
- The token-removal request is drafted only after a trusted upload has succeeded, so a project is never left unable to publish.
- The generated publish workflow never builds from a branch, never uploads a file that is not in its manifest,
  and for a final never uploads bytes other than the voted ones.
- Registering trusted publishers stays with the package owners.
  The registration script runs only when the owner starts it, in a session they signed in to; no agent runs it.
- Magpie never creates the environment that gates a registry identity: it is declared in `.asf.yaml`, or created by hand from the exact settings the plan lists.

## Alternatives

**Extend H-RL-01 with sub-checks.**
One finding would mix unrelated gaps with one priority, and H-RL-01 is external while most of these are file checks.
Rejected.

**Generate one workflow.**
Simpler, but the copy of the workflow that runs is the tag's, so a tag can carry its own weakened checks.
Rejected; the start workflow on the default branch is what makes the checks binding.

**Wait for shared actions in `apache/infrastructure-actions` or `apache/tooling-actions`.**
They would replace much of the template with a few `uses:` lines and are proposed on dev@tooling.
Not rejected: the templates come first, and a template switches to an action once one exists, keeping the same measures.

**PyPI-specific checks.**
The tag, build, approval and compare properties hold for npm, Maven Central and crates.io as well.
Rejected for the audit; only the recipes are per registry.

## Named teams in `.asf.yaml` (under discussion)

H-ASF-01 refuses every team in `.asf.yaml`, so under `asf` the `creation` ruleset, whose only bypass is the release-managers team, goes into an INFRA ticket.
That is stricter than the configuration service needs, and it holds up projects such as Apache Airflow (INFRA-28857) that want the ruleset in `.asf.yaml`.
This section proposes letting a project name the teams it has listed; it changes nothing until it is decided.

**What the configuration service does.**
The [`.asf.yaml` documentation](https://github.com/apache/infrastructure-asfyaml#rulesets) and its
[rulesets code](https://github.com/apache/infrastructure-asfyaml/blob/main/asfyaml/feature/github/rulesets.py) show that:

- convenience rulesets take `bypass_teams` as team slugs, and the service resolves each slug to an ID through the organisation;
  a slug it cannot resolve raises an error, which is the failure H-ASF-01 was written against;
- convenience syntax produces only `deletion`, `non_fast_forward`, `required_signatures`, `required_linear_history`, `pull_request` and `required_status_checks` rules: it has no `creation` rule;
- raw rulesets are passed through as written, so a raw `bypass_actors` entry of `actor_type: Team` needs the team's numeric `actor_id`;
- environment `required_reviewers` may be `type: Team` entries, and GitHub ignores a team that is not `visible`.

So a team that is visible and that the service can resolve is safe to name, and the `creation` ruleset can only be written in raw syntax, with the team's numeric ID.

**Proposal.**

- A new key, `repo_health.hardening.asf_teams`, lists the teams a project may name, each as a slug and its numeric ID (`gh api orgs/<org>/teams/<slug> --jq .id`); `publish.release_managers_team` must be one of them.
- H-ASF-01 becomes ".asf.yaml names only listed teams": a `bypass_teams` slug, a `Team` reviewer or a raw `Team` bypass actor that is not on the list is a GAP, as is a listed team that is not visible when the audit runs with `--repo`.
- The generated hook keeps refusing every team on a line it cannot check, and accepts a listed team only in a one-line form it can: `bypass_teams: ["<slug>"]`, `- {id: <slug>, type: Team}`, and `- {actor_id: <id>, actor_type: Team, bypass_mode: always}`.
- Under `asf`, the publish drafts put the `creation` ruleset in the `.asf.yaml` fragment, with the listed ID; the INFRA ticket shrinks to creating the visible release-managers team when the project has none.
- For Airflow, INFRA-28857 then needs only the team, and the planned `.asf.yaml` change can carry the ruleset.

**Open points.**

1. Whether to ask for a `restrict_creation` key in the convenience syntax of `infrastructure-asfyaml` instead: the ruleset could then name the team by slug, and the list would need no IDs.
2. Whether a team's visibility should be read at every audit with `--repo`, or confirmed once when the team is listed.
3. How the list stays in step with the project's release managers; the team's membership is INFRA's, not the project's.

## Decided

1. Release tags can be created only by release managers (a `creation` rule with a release-managers team as the only bypass), and moved or deleted by no one.
2. The trusted-publisher registration script ships with Magpie, for package owners to run themselves.
3. `environment-put` is not granted to the hardening caller.
4. Reviewers' GitHub logins come from the user configuring the skills; for ASF projects, past release managers from the mail archive are proposed as candidates.
5. Release candidates are uploaded to the registry, as `rcN` versions.
6. Build attestations are on by default.

## Open questions

1. A release-managers team in ASF repositories: whether INFRA can provide one per project (GitHub refuses secret teams as ruleset bypass actors), and how it stays in step with the release managers.
   Apache Airflow asked for its own in [INFRA-28857](https://issues.apache.org/jira/browse/INFRA-28857); its answer sets the pattern for the `asf` route.
2. Whether `.asf.yaml` may name the teams a project lists: see [Named teams in `.asf.yaml`](#named-teams-in-asfyaml-under-discussion).
