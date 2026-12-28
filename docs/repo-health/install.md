<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Install & first runs](#install--first-runs)
  - [Before the first run](#before-the-first-run)
  - [Works well with](#works-well-with)
  - [Try these first](#try-these-first)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Install & first runs

Install just this family — one plugin, 11 skills. Audits and fixes for repository health findings.

Once you have [added the marketplace](../setup/marketplace-install.md):

```text
/plugin install magpie-repo-health@apache-magpie
```

New to Magpie? The [quick start](../quick-start.md) walks the whole path in
one place — install, the first `/magpie-setup:setup` run, and a recording of it
happening — plus the other agents and the secure-isolation setup to run next.

The first repo-health skill you run opens with a one-minute
[welcome guide](../../plugins/magpie-setup/skills/setup/setup_preflight/guides/repo-health.md):
the typical flow, what needs configuring, what to ask it, and how to make it yours.
Dismiss it, or hide it for good, from its last line;
*"show the repo-health welcome again"* or `/magpie-setup:welcome-guide repo-health` brings it back.

## Before the first run

<!-- BEGIN generated: skill-config (tools/dev/check-skill-config.py --fix) -->

![An animated `/magpie-setup:setup config` run for the repo-health family: the check failing, the values derived from the repository, one question for the rest, and personal files written](../../assets/quickstart/wizard/repo-health.svg)

*Illustrative — the real run derives more and asks better. What is true is
the shape: it runs itself, it writes only your personal layer, and it
stages nothing.*

Every skill here resolves project-specific values from the adopter's
[`<project-config>/`](../../plugins/magpie-setup/templates/) directory — which is
your personal layer first — `.apache-magpie-local/` (gitignored) in a
project that adopted Magpie, `<git-common-dir>/apache-magpie/` in one
that did not — then `.apache-magpie-overrides/` (committed, the project's).

**For yourself:** `/magpie-setup:setup config` scaffolds and fills these locally
(`/magpie-setup config` on a [pinned-snapshot install](../setup/marketplace.md#skill-names-differ-by-install-method)).
Nothing is staged, nothing is committed, and it works on a repository that
has never adopted Magpie.

**For the project:** [`/magpie-setup:setup adopt`](../setup/team-adoption.md)
commits them for every contributor, either scaffolded directly or promoted
from what you configured locally.

**Required.** Without these a skill would act on a guess, so it stops and
says which file is missing.

| File | What it carries | Read by |
|---|---|---|
| [`fix-workflow.md`](../../plugins/magpie-setup/templates/fix-workflow.md) | Fork / clone / toolchain specifics, backport-label policy, commit-trailer wording, PR scrubbing, private-PR fallback. | `audit-finding-fix` |
| [`project.md`](../../plugins/magpie-setup/templates/project.md) | Project manifest. Identity, repositories, mailing lists, tools enabled, CVE tooling, GitHub project-board + issue-template field declarations. The single file every skill reads to resolve project-scoped references. | `hardening-apply` |
| [`repo-health-config.md`](../../plugins/magpie-setup/templates/repo-health-config.md) | Per-skill switches: deprecated runner labels, zizmor rule classes, dependency managers, SPDX expression, flaky-test thresholds. | `ci-runner-audit`, `dependency-license-audit`, `dependency-vulnerability-audit`, `flaky-test-triage`, `hardening-audit`, `hardening-guide`, `license-compliance-audit`, `workflow-security-audit` |
| [`runtime-invocation.md`](../../plugins/magpie-setup/templates/runtime-invocation.md) | Build prerequisite, run-a-single-file recipe, stream-capture conventions, network/dependency handling. | `audit-finding-fix` |

<!-- END generated: skill-config -->

<!-- BEGIN generated: companion-skills (tools/dev/check-companion-skills.py --fix) -->

## Works well with

Third-party packages, none of them required: this family works with none of
them installed, and Magpie neither bundles nor depends on any. They are named
because they are what a maintainer goes looking for next, and because the
answer differs by agent.

**[Aikido Security](https://www.aikido.dev/)** — Aikido

SAST, secrets and infrastructure-as-code scanning surfaced in the session.

*With this family:* Covers the infrastructure-as-code surface that workflow-security-audit does not read.

Available on **Claude Code** only.

**[Claude Security](https://code.claude.com/docs/en/claude-security)** — Anthropic

A multi-agent vulnerability scan of your own repository, run inside the session; each finding carries a severity, a CWE category and reproduction steps, and the ones you pick become patch files you review before applying.

*With this family:* The audits here read dependencies, workflows and licences. This reads the project's own code, which none of them do.

Available on **Claude Code** only.

Claude Code only: it drives subagents and a scan workflow that Agent Plugins 1.0 has no component for. Listed with its harness named rather than presented as the answer for everyone.

Install commands per agent are in
[**Companion skill packages**](../setup/companion-skills.md).

<!-- END generated: companion-skills -->

## Try these first

*Illustrative shapes, not real transcripts — your output will differ. Nothing
below sends, merges, or posts anything without you confirming it.*

**Check how the repository is hardened.**

```text
/magpie-repo-health:hardening-audit
```

![A hardening-audit run that picked the self-admin profile, listed four measures with gaps, one it could not confirm and one opted out, and changed no setting or file](../../assets/quickstart/families/repo-health/hardening-audit.svg)

**Be walked through hardening at your own pace.**

```text
/magpie-repo-health:hardening-guide
```

It asks how much you want explained, plans the measures by priority, and can be paused and resumed later; [Hardening guide](hardening-guide.md) has the details.

**Close the hardening gaps you picked.**

```text
/magpie-repo-health:hardening-apply
```

![A hardening-apply run that showed the diff for three workflow and Dependabot measures, committed it locally on a yes, drafted the PR text, and planned one tag-ruleset change that waits for its own confirmation](../../assets/quickstart/families/repo-health/hardening-apply.svg)

**Audit the Actions workflows.**

```text
/magpie-repo-health:workflow-security-audit
```

![A workflow-security-audit run: one high-severity zizmor finding where a fork-triggered workflow can reach secrets, and two medium findings about pinning and permissions, with nothing edited](../../assets/quickstart/families/repo-health/workflow-security-audit.svg)

**Find retired CI runners.**

```text
/magpie-repo-health:ci-runner-audit
```

![A ci-runner-audit run listing two jobs on retired runner labels, one macOS job whose setup action asks for the wrong architecture, and one broad candidate marked as triage input, with no workflow edited](../../assets/quickstart/families/repo-health/ci-runner-audit.svg)

**Cut your CI time.**

```text
/magpie-repo-health:workflow-optimization
```

![A workflow-optimization run that read a week of run history and proposed numbered findings from a broken setup step to smaller runners, grouped into pull requests to land in order, without editing anything](../../assets/quickstart/families/repo-health/workflow-optimization.svg)

**Find the flaky tests.**

```text
/magpie-repo-health:flaky-test-triage
```

![A flaky-test-triage run separating two intermittently failing CI jobs from one that fails every run, reporting job-level evidence rather than a diagnosis](../../assets/quickstart/families/repo-health/flaky-test-triage.svg)

**Audit dependencies for CVEs.**

```text
/magpie-repo-health:dependency-vulnerability-audit
```

![A dependency vulnerability audit run grouping pip-audit findings by severity, listing one with no fix separately, and proposing upgrades without applying any](../../assets/quickstart/families/repo-health/dependency-vulnerability-audit.svg)

**Check your dependencies' licenses.**

```text
/magpie-repo-health:dependency-license-audit
```

![A dependency-license-audit run under the ASF policy that flagged one forbidden dependency, one allowed only in convenience binaries and one with no license metadata, and proposed remedies without touching a manifest](../../assets/quickstart/families/repo-health/dependency-license-audit.svg)

**Check LICENSE, NOTICE and SPDX headers.**

```text
/magpie-repo-health:license-compliance-audit
```

![A license-compliance-audit run that found the LICENSE file, a NOTICE without a copyright line and a few source files with missing or mismatched SPDX headers, and proposed a remedy per class without modifying any file](../../assets/quickstart/families/repo-health/license-compliance-audit.svg)

**Fix the lint findings.**

```text
/magpie-repo-health:audit-finding-fix
```

![An audit-finding-fix run that grouped five ruff findings by fix strategy, fixed them on a confirmation, re-ran ruff to show each one cleared, and committed locally without opening a pull request](../../assets/quickstart/families/repo-health/audit-finding-fix.svg)
