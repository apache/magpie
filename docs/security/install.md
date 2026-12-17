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

Install just this family — one plugin, 16 skills. The security-report lifecycle, from intake through CVE publication.

Once you have [added the marketplace](../setup/marketplace-install.md):

```text
/plugin install magpie-security@apache-magpie
/plugin install magpie-security-tools@apache-magpie   # the framework tools the skills run
```

New to Magpie? The [quick start](../quick-start.md) walks the whole path in
one place — install, the first `/magpie-setup:setup` run, and a recording of it
happening — plus the other agents and the secure-isolation setup to run next.

The first security skill you run opens with a one-minute
[welcome guide](../../plugins/magpie-setup/skills/setup/setup_preflight/guides/security.md):
the typical flow, configuring Magpie, what to ask it, and how to make it yours.
Dismiss it, or hide it for good, from its last line;
*"show the security welcome again"* or `/magpie-setup:welcome-guide security` brings it back.

## Before the first run

<!-- BEGIN generated: skill-config (tools/dev/check-skill-config.py --fix) -->

![An animated `/magpie-setup:setup config` run for the security family: the check failing, the values derived from the repository, one question for the rest, and personal files written](../../assets/quickstart/wizard/security.svg)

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
| [`canned-responses.md`](../../plugins/magpie-setup/templates/canned-responses.md) | Reusable reporter-facing reply templates. | `issue-invalidate`, `issue-triage` |
| [`fix-workflow.md`](../../plugins/magpie-setup/templates/fix-workflow.md) | Fork / clone / toolchain specifics, backport-label policy, commit-trailer wording, PR scrubbing, private-PR fallback. | `issue-fix` |
| [`milestones.md`](../../plugins/magpie-setup/templates/milestones.md) | Milestone naming conventions + create-and-assign recipe. | `issue-sync` |
| [`project.md`](../../plugins/magpie-setup/templates/project.md) | Project manifest. Identity, repositories, mailing lists, tools enabled, CVE tooling, GitHub project-board + issue-template field declarations. The single file every skill reads to resolve project-scoped references. | `cve-allocate`, `issue-deduplicate`, `issue-fix`, `issue-import`, `issue-import-from-md`, `issue-import-from-pr`, `issue-import-from-scan`, `issue-import-via-forwarder`, `issue-invalidate`, `issue-triage`, `model-verify`, `submit-to-oss-scan`, `tracker-stats-dashboard` |
| [`release-trains.md`](../../plugins/magpie-setup/templates/release-trains.md) | Active release branches, release-manager attribution per cut, rotation rosters, security-team roster. | `issue-triage` |
| [`scanner-products.md`](../../plugins/magpie-setup/templates/scanner-products.md) | Private scanner product names, and the finder-anonymisation rule applied before anything is quoted publicly. | `issue-sync` |
| [`scope-labels.md`](../../plugins/magpie-setup/templates/scope-labels.md) | Scope label → CVE product / `packageName` / own-integration names / collection-URL mapping. Exactly one scope label per tracker. | `issue-deduplicate`, `issue-import-from-md`, `issue-import-from-pr`, `issue-triage`, `tracker-stats-dashboard` |
| [`security-intake-config.md`](../../plugins/magpie-setup/templates/security-intake-config.md) | Capability-flag vocabulary for the intake path: how reports arrive, what counts as in scope, and what a receipt says. | `issue-import` |
| [`security-model.md`](../../plugins/magpie-setup/templates/security-model.md) | Authoritative URL for the project's Security Model + known-useful anchors + drafting rule. | `issue-triage`, `model-prepare`, `model-update`, `model-verify`, `submit-to-oss-scan` |
| [`security-tracker-stats.md`](../../plugins/magpie-setup/templates/security-tracker-stats.md) | Which tracker fields and windows the stats dashboard reads, and what it publishes. | `tracker-stats-dashboard` |
| [`title-normalization.md`](../../plugins/magpie-setup/templates/title-normalization.md) | Regex cascade the `security-cve-allocate` skill applies to tracker titles before pasting them into the CVE-tool allocation form. | `cve-allocate` |

**Optional.** Each has a documented fallback; absent, the skill still runs.

| File | What it carries | Read by |
|---|---|---|
| [`distributor-list.md`](../../plugins/magpie-setup/templates/distributor-list.md) | The embargo distributor list a pre-announcement goes to, and what it may contain. Absent, no pre-announcement is proposed. | `issue-sync` |
| [`naming-conventions.md`](../../plugins/magpie-setup/templates/naming-conventions.md) | Project-specific editorial rules. Keep only the ones that differ from the generic rules in `../../AGENTS.md`. | `issue-sync` |
| [`privacy-llm.md`](../../plugins/magpie-setup/templates/privacy-llm.md) | Which model tier may see which class of content, for projects routing foundation-private information away from third-party models. | `issue-import` |

<!-- END generated: skill-config -->

<!-- BEGIN generated: companion-skills (tools/dev/check-companion-skills.py --fix) -->

## Works well with

Third-party packages, none of them required: this family works with none of
them installed, and Magpie neither bundles nor depends on any. They are named
because they are what a maintainer goes looking for next, and because the
answer differs by agent.

**[Aikido Security](https://www.aikido.dev/)** — Aikido

SAST, secrets and infrastructure-as-code scanning surfaced in the session.

*With this family:* A second opinion from a conventional scanner, and a different class of finding — committed secrets — from the ones a code-reading scan surfaces.

Available on **Claude Code** only.

**[Claude Security](https://code.claude.com/docs/en/claude-security)** — Anthropic

A multi-agent vulnerability scan of your own repository, run inside the session; each finding carries a severity, a CWE category and reproduction steps, and the ones you pick become patch files you review before applying.

*With this family:* This family handles reports that arrive — intake, triage, CVE, advisory. Scanning finds the ones nobody reported. The two meet at security-issue-import-from-scan, which imports scanner output as trackers.

Available on **Claude Code** only.

Claude Code only: it drives subagents and a scan workflow that Agent Plugins 1.0 has no component for. Listed with its harness named rather than presented as the answer for everyone.

**[Alpha-Omega threat model](https://github.com/alpha-omega-security/threat-model)** — Alpha-Omega

The skill set behind the threat-model rubric: recon, surface, interview, authoring, backtest, sidecar and triage, producing a model in the §1.1–§1.19 structure.

*With this family:* The `alpha-omega` implementation of the security-model contract. A project that names it in `security_model.implementation` has model-prepare delegate drafting and backtesting to these skills, and triage route findings through them; model-verify and model-update run built-in. Without it, or with `built-in`, the skills follow the published rubric by URL.

Available on **Claude Code** only.

Installing it means first adding a marketplace Magpie does not publish — `alpha-omega-security/threat-model`. The install flow asks before it does, and names whose it is.

One implementation of the [security-model contract](../../tools/security-model/README.md); the choice is the project's, like every other entry here. Claude Code only, installed at user scope so every project's model is measured against the same copy. For a project that names `alpha-omega`, the security family's pre-flight reminds when it is missing, behind its marketplace, or newer than the rubric a model records.

Install commands per agent are in
[**Companion skill packages**](../setup/companion-skills.md).

<!-- END generated: companion-skills -->

## Try these first

*Illustrative shapes, not real transcripts — your output will differ. Nothing
below sends, merges, or posts anything without you confirming it.*

**Pull new reports out of the mailbox.**

```text
/magpie-security:issue-import
```

![An issue-import run: two security@ reports that become Needs-triage trackers with receipts drafted unless you say otherwise, and a scanner dump proposed for a canned reply with no tracker](../../assets/quickstart/families/security/issue-import.svg)

**Recognise a report a broker relayed for someone else.**

```text
/magpie-security:issue-import-via-forwarder
```

![An issue-import-via-forwarder run on one thread: the relay detected because sender and preamble both match, a proposed reporter credit with the text it was lifted from, and receipts routed to the forwarder, all handed back without any write](../../assets/quickstart/families/security/issue-import-via-forwarder.svg)

**Open a tracker for a fix that is already a public PR.**

```text
/magpie-security:issue-import-from-pr
```

![An issue-import-from-pr run on a merged PR: a proposed tracker in Assessed with the scope detected from the changed files, the PR's milestone, the reporter credit left blank, and nothing created until you reply](../../assets/quickstart/families/security/issue-import-from-pr.svg)

**Import a markdown file of findings.**

```text
/magpie-security:issue-import-from-md
```

![An issue-import-from-md run that parsed four findings into a table with severity and a possible duplicate, proposed importing all of them as Needs-triage trackers, and waits for one answer covering the file](../../assets/quickstart/families/security/issue-import-from-md.svg)

**Triage a scanner's output in bulk.**

```text
/magpie-security:issue-import-from-scan
```

![An issue-import-from-scan run that sorted twelve scan findings into buckets with their grounding, kept the report local, and offers a decision per finding, where only the import-as-tracker bucket can create a tracker](../../assets/quickstart/families/security/issue-import-from-scan.svg)

**Triage what came in.**

```text
/magpie-security:issue-triage
```

![An issue-triage run classifying four trackers as valid, defence-in-depth, info-only and a probable duplicate, with every disposition still a proposal](../../assets/quickstart/families/security/issue-triage.svg)

**Bring a tracker up to date.**

```text
/magpie-security:issue-sync
```

![An issue-sync run on one tracker: the observed labels, fix PR and reporter thread, five numbered changes including a draft update to the reporter, and the next step, with nothing applied or sent until you pick](../../assets/quickstart/families/security/issue-sync.svg)

**Merge two trackers for the same bug.**

```text
/magpie-security:issue-deduplicate
```

![An issue-deduplicate run that checks both trackers share a scope and are open, then proposes the merged body with both credits, the rollup entries, the duplicate label, the close and a CVE JSON regeneration, for confirmation item by item](../../assets/quickstart/families/security/issue-deduplicate.svg)

**Close a report the team agreed is not a security issue.**

```text
/magpie-security:issue-invalidate
```

![An issue-invalidate run that finds nothing blocking the close of an info-only tracker and proposes labels, a closing comment, a board archive, a rollup entry and a drafted reply to the reporter, with no default answer](../../assets/quickstart/families/security/issue-invalidate.svg)

**Allocate a CVE for a valid report.**

```text
/magpie-security:cve-allocate
```

![A cve-allocate run that passes the blocker checks, prints the CVE-ready title for the allocation form, takes the allocated ID back, and proposes five tracker updates before handing off to issue-sync](../../assets/quickstart/families/security/cve-allocate.svg)

**Draft the public fix.**

```text
/magpie-security:issue-fix
```

![An issue-fix run that syncs the tracker, proposes a plan with a neutral branch name and PR title, implements it after confirmation, checks that no public text reveals the security nature of the change, and opens the PR from your fork only on a yes](../../assets/quickstart/families/security/issue-fix.svg)

**Draft a first security model.**

```text
/magpie-security:model-prepare
```

![A model-prepare run that mines what the project already says, drafts a model with a provenance tag on every claim and open questions for the guesses, backtests it against past reports, and proposes one PR that is not opened without a yes](../../assets/quickstart/families/security/model-prepare.svg)

**Check the security model is findable and complete.**

```text
/magpie-security:model-verify
```

![A model-verify run: one repository whose AGENTS.md does not lead to the security model, two missing or partial model sections, and one proposed PR and one proposed mail, neither opened nor sent](../../assets/quickstart/families/security/model-verify.svg)

**Feed the team's decisions back into the model.**

```text
/magpie-security:model-update
```

![A model-update run that routes closed trackers blind through the current model, proposes one known non-finding with the claim that discharges it and two model gaps, and shows a passing regression check, with nothing written before approval](../../assets/quickstart/families/security/model-update.svg)

**Enrol the project in the OSS scanner.**

```text
/magpie-security:submit-to-oss-scan
```

![A submit-to-oss-scan run that lists the eligibility facts, drafts project.yaml, a Dockerfile and a threat model derived from the security model, and hands you the commands to test the build yourself before any PR](../../assets/quickstart/families/security/submit-to-oss-scan.svg)

**See how the tracker is doing.**

```text
/magpie-security:tracker-stats-dashboard
```

![A tracker-stats-dashboard run that names its config, asks before a long fetch, renders the HTML dashboard, and summarises the last full quarter and a labelled projection for the current one, without touching the tracker](../../assets/quickstart/families/security/tracker-stats-dashboard.svg)
