<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Hardening levels: what to fix first, and how far to go](#hardening-levels-what-to-fix-first-and-how-far-to-go)
  - [The priority levels](#the-priority-levels)
  - [The project types](#the-project-types)
  - [Choosing](#choosing)
  - [Review-then-commit and commit-then-review (ASF)](#review-then-commit-and-commit-then-review-asf)
  - [Private vulnerability reports (ASF)](#private-vulnerability-reports-asf)
  - [How ASF projects map to the types](#how-asf-projects-map-to-the-types)
  - [Related](#related)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Hardening levels: what to fix first, and how far to go

The repository-hardening catalogue lists many measures, and few projects need every one of them.
Each measure therefore has a **priority level**, and each project chooses a **target level**:
the measures up to the target are its to-do list, the rest are worth doing later.
The [`hardening-audit`](../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md) skill suggests a target from what the repository shows,
and the maintainers confirm or correct it.

## The priority levels

The levels add up: a project at `standard` handles every measure that applies to it at `critical`, `essential` and `standard`.
Each name says who should handle the level.

| # | Level | Who handles it | What sits here |
|---|---|---|---|
| 1 | `critical` | Every repository, now | Attacks that are used in practice and mostly cheap to stop: untrusted pull request code reaching secrets, moving action tags, unreviewed pushes to the default branch, long-lived publishing and cloud credentials, pull request code on self-hosted runners |
| 2 | `essential` | Every project, before its next release | Release tags that cannot move, required checks, code owners on CI and release files, secrets scoped to the steps that use them, no cache in release workflows, a security contact |
| 3 | `standard` | Every active project | Least privilege for cloud identities, separate build and publish jobs, immutable releases, static analysis, dependency updates with a cooldown, cloud audit logs of every administrative operation kept where CI cannot change them |
| 4 | `advanced` | Projects that publish from CI or run their own cloud or runners | Infrastructure as code with reviewed plan and apply, provenance and SBOM attestations, credential rotation, short token lifetimes, logged secret and key access, the GitHub audit log streamed to storage that cannot be edited |
| 5 | `exemplary` | Nice to have | Signed commits, Scorecard, settings read back after every change, drift detection, Git and token events in the audit log stream |

The ranking weighs, in order: whether the attack has been used against real projects, what an attacker gains (the default branch, the secrets, the published artefacts), and what the measure costs.
A measure that only applies to some setups, such as cloud access or publishing, keeps its level; where the setup is absent the audit finds nothing to check, so the project never has to decide whether a measure applies, only how deep to go.

## The project types

The project type suggests the target level.

| Type | What it means | Suggested target |
|---|---|---|
| `quiet` | Few changes and releases; CI builds and tests but publishes nothing | `essential` |
| `active` | Regular commits or releases, or several people committing | `standard` |
| `publishing` | CI publishes packages, images or release assets | `advanced` |
| `infrastructure` | CI reaches cloud accounts or runs on self-hosted runners | `advanced`; consider `exemplary` |

`repo-hardening-project-type` infers the type from the repository and shows its evidence:

- **infrastructure:** a cloud login action (AWS, Google Cloud, Azure), a job on a self-hosted runner, or a cloud provider configured for the audit;
- **publishing:** a publishing action or command in a workflow (PyPI, npm, Maven `deploy`, container pushes, GitHub release uploads and similar);
- **active:** in the last year, at least 24 commits, 3 distinct authors, or one tag;
- **quiet:** none of these.

The most exposed type the evidence supports wins.
When the history cannot be read (no git, a shallow checkout), the project is assumed `active` rather than `quiet`, and the reason is shown.

## Choosing

1. Start from the suggested type, and correct it when the evidence misses something:
   a release workflow in another repository, or a nightly build that uploads somewhere the patterns do not recognise.
2. Record it as `project_type` in the `repo_health.hardening` block of `.apache-magpie-overrides/repo-health-config.md`.
   `setup adopt` asks for it; afterwards it is a reviewed change to that file.
3. Aim higher with `target_level` when the project's exposure is larger than its type suggests:
   many downstream users, a package other projects install by default, or a recent incident.
   Lowering the target below the suggestion is possible, but deserves a comment in the file saying why.
4. Move a single measure with `priority_overrides`, by level number or name.
   Drop a measure only by opting out of it, with a reason.

```yaml
repo_health:
  hardening:
    project_type: publishing
    # target_level: exemplary     # only to aim above or below the type's suggestion
    priority_overrides:
      H-BR-08: standard           # signed commits matter to this project
```

The audit lists open measures within the target by priority, and the measures beyond it in a separate section at the end.
Measures beyond the target are still checked, but are left out of requests to the repository admins, so a request never asks for more than the project has chosen.

## Review-then-commit and commit-then-review (ASF)

ASF projects choose how changes land.
Under **review-then-commit** (RTC), every change is reviewed before it is merged;
under **commit-then-review** (CTR), committers land changes and the project reviews them afterwards.
Both are legitimate; the choice is the project's own.

H-BR-01, which requires an approved pull request for every change to the default branch, is the RTC rule written into branch protection.
For an RTC project it is `critical`; for a CTR project it is `advanced`,
so the audit does not press a project to change its review rules, while projects with more at stake are still pointed at it.
H-BR-06, required code-owner review, moves with it from `essential` to `advanced`:
GitHub requires code-owner review only as part of the same pull request rule.
Record the answer as `review_policy: rtc` or `review_policy: ctr`; until it is recorded, the audit asks and shows both at their RTC levels.
Outside the ASF profile the question is not asked.

## Private vulnerability reports (ASF)

H-CC-02 turns on GitHub's private vulnerability reporting.
Elsewhere it is `standard`; under the ASF profile it is `exemplary`.
ASF projects take reports on their private security lists,
and a project that wants another intake agrees it with security@apache.org first.

## How ASF projects map to the types

| Kind of project | Typical setup | Type |
|---|---|---|
| Podlings, and small or quiet projects | Source-only releases signed by the release manager; CI only builds and tests | `quiet` |
| Typical active projects | The release manager publishes; snapshots and the website are published from CI | `active`, or `publishing` when CI deploys snapshots |
| Projects publishing from CI | Container images, PyPI, npm or Helm packages, nightly builds | `publishing` |
| Projects with their own cloud or runners | Cloud accounts, self-hosted or cloud runners, published storage | `infrastructure` |

## Related

- [Hardening guide](hardening-guide.md): a paced, explained walk through the measures up to your target level.
- [Repository hardening design](../designs/2026-12-12-repo-hardening.md): the catalogue, the management model and opt-outs.
- [`tools/repo-hardening`](../../tools/repo-hardening/README.md): the catalogue fields, `repo-hardening-project-type` and `repo-hardening-report`.
- [`tools/repo-health-config`](../../tools/repo-health-config/README.md): the `repo_health.hardening` block.
