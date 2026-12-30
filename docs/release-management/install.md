<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Install & first runs](#install--first-runs)
  - [Before the first run](#before-the-first-run)
  - [Try these first](#try-these-first)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Install & first runs

Install just this family — one plugin, 11 skills. The 14-step ASF release lifecycle. The agent never holds your signing key.

Once you have [added the marketplace](../setup/marketplace-install.md):

```text
/plugin install magpie-release-management@apache-magpie
```

New to Magpie? The [quick start](../quick-start.md) walks the whole path in
one place — install, the first `/magpie-setup:setup` run, and a recording of it
happening — plus the other agents and the secure-isolation setup to run next.

The first release-management skill you run opens with a one-minute
[welcome guide](../../plugins/magpie-setup/skills/setup/setup_preflight/guides/release-management.md):
the typical flow, what needs configuring, what to ask it, and how to make it yours.
Dismiss it, or hide it for good, from its last line;
*"show the release-management welcome again"* or `/magpie-setup:welcome-guide release-management` brings it back.

## Before the first run

<!-- BEGIN generated: skill-config (tools/dev/check-skill-config.py --fix) -->

![An animated `/magpie-setup:setup config` run for the release-management family: the check failing, the values derived from the repository, one question for the rest, and personal files written](../../assets/quickstart/wizard/release-management.svg)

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
| [`pmc-roster.md`](../../plugins/magpie-setup/templates/pmc-roster.md) | Who is binding. Read wherever a vote is counted or a PMC-only action is gated. | `promote`, `vote-tally` |
| [`release-build.md`](../../plugins/magpie-setup/templates/release-build.md) | How this project builds and signs artefacts: reproducible source-archive recipe (`git archive` + `.gitattributes`), build command, the project's optional convenience artefacts (each with its own build, staging, reproducibility mode, vote scope and publish channel), artefact names, checksum algorithm, optional reproducibility checks. | `rc-cut`, `verify-rc` |
| [`release-management-config.md`](../../plugins/magpie-setup/templates/release-management-config.md) | Vote window and pass rule, distribution backend and paths, announce/vote list addresses, retention rule. | `announce-draft`, `archive-sweep`, `audit-report`, `backport-sync`, `keys-sync`, `prepare`, `promote`, `rc-cut`, `verify-rc`, `vote-draft`, `vote-tally` |
| [`release-trains.md`](../../plugins/magpie-setup/templates/release-trains.md) | Active release branches, release-manager attribution per cut, rotation rosters, security-team roster. | `archive-sweep`, `backport-sync`, `prepare` |

**Optional.** Each has a documented fallback; absent, the skill still runs.

| File | What it carries | Read by |
|---|---|---|
| [`canned-responses.md`](../../plugins/magpie-setup/templates/canned-responses.md) | Reusable reporter-facing reply templates. | `announce-draft`, `vote-draft` |
| [`ipmc-roster.md`](../../plugins/magpie-setup/templates/ipmc-roster.md) | Incubator PMC roster for ASF podling votes | `promote`, `vote-tally` |
| [`project.md`](../../plugins/magpie-setup/templates/project.md) | Project manifest. Identity, repositories, mailing lists, tools enabled, CVE tooling, GitHub project-board + issue-template field declarations. The single file every skill reads to resolve project-scoped references. | `audit-report`, `prepare` |

<!-- END generated: skill-config -->

## Try these first

*Illustrative shapes, not real transcripts — your output will differ. Nothing
below sends, merges, or posts anything without you confirming it.*

**Open the release plan.**

```text
/magpie-release-management:prepare
```

![A prepare run that drafts the 1.4.0 planning issue and asks before creating it, leaving the version-bump PR to prepare prep](../../assets/quickstart/families/release-management/prepare.svg)

**Bring a milestone's merged PRs to a release branch.**

```text
/magpie-release-management:backport-sync
```

The run proposes each pick and the fast-forward that lands the sync PR, and each needs your yes.

**Add your signing key to KEYS.**

```text
/magpie-release-management:keys-sync
```

![A keys-sync run that checks the public key against the ASF strength floor, drafts the KEYS block and the svn commands for you to run, and reminds you to upload the key, never touching the private key or committing](../../assets/quickstart/families/release-management/keys-sync.svg)

**Cut a release candidate.**

```text
/magpie-release-management:rc-cut
```

![An rc-cut run that checks the prep PR merged and the tag is free, then lists the tag, build, sign, checksum and dist/dev staging commands for you to run with your own key, and drafts the planning-issue comment only on your confirmation](../../assets/quickstart/families/release-management/rc-cut.svg)

**Check an RC before you vote.**

```text
/magpie-release-management:verify-rc
```

![A verify-rc run: green checks across signatures, checksums, licence headers, prohibited binaries, the source tree and version strings, one warning about a NOTICE change to review, and a PASS-WITH-WARNINGS verdict that does not replace your own checks before voting](../../assets/quickstart/families/release-management/verify-rc.svg)

**Draft the vote email.**

```text
/magpie-release-management:vote-draft
```

![A vote-draft run that confirms verify-rc passed and the 72-hour window, then drafts the VOTE subject and body for you to send yourself, and the planning-issue comment for you to confirm](../../assets/quickstart/families/release-management/vote-draft.svg)

**Tally the vote thread.**

```text
/magpie-release-management:vote-tally
```

![A vote-tally run counting three binding +1s and no -1s, and drafting the RESULT email without sending it](../../assets/quickstart/families/release-management/vote-tally.svg)

**Promote the release after the vote.**

```text
/magpie-release-management:promote
```

![A promote run that confirms the vote passed, the release directory is empty and you are on the PMC, then lists the svn mv and final tag commands for you to run, with the mirror and one-hour announce wait, and proposes the promoted label for you to apply](../../assets/quickstart/families/release-management/promote.svg)

**Draft the announcement.**

```text
/magpie-release-management:announce-draft
```

![An announce-draft run that checks the one-hour promote wait, drafts the ANNOUNCE email linking the download page with a reminder to send from your apache.org address, and asks before opening the site-bump draft PR, never sending mail or merging](../../assets/quickstart/families/release-management/announce-draft.svg)

**Archive old releases.**

```text
/magpie-release-management:archive-sweep
```

![An archive-sweep run that keeps the latest release of each train, marks two older releases past retention, flags an orphan without proposing a command for it, and lists the svn mv commands for you to run](../../assets/quickstart/families/release-management/archive-sweep.svg)

**Record the release for the audit log.**

```text
/magpie-release-management:audit-report
```

![An audit-report run that assembles the release record from public sources, marks a field it could not find as MISSING rather than guessing it, and asks before opening the audit-log PR](../../assets/quickstart/families/release-management/audit-report.svg)
