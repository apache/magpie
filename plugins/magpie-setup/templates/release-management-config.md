<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Apache Foo: release-management configuration (filled example)](#apache-foo-release-management-configuration-filled-example)
  - [Identifiers](#identifiers)
  - [Backends](#backends)
  - [Distribution URLs](#distribution-urls)
  - [Signing](#signing)
    - [Automated release signing (🪶 ASF-specific, optional)](#automated-release-signing--asf-specific-optional)
  - [Vote](#vote)
    - [Approval, non-list variants](#approval-non-list-variants)
  - [Announce](#announce)
    - [Announce, non-list variants](#announce-non-list-variants)
  - [Archive](#archive)
  - [Audit log](#audit-log)
  - [Category-X dependency denylist](#category-x-dependency-denylist)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Apache Foo: release-management configuration (filled example)

**This file is a placeholder ahead of the release-management skill
family landing.** None of the `release-*` skills exist in the
framework yet (the family is proposed per
[`docs/release-management/README.md`](../../../docs/release-management/README.md)
and [`docs/modes.md`](../../../docs/modes.md#drafting)). The keys
below match the
[release-management spec](../../../tools/spec-loop/specs/release-management-skills.md#adopter-contract)
and are the values the future skills will read. New adopters
should copy this file into their own
`<project-config>/release-management-config.md` and replace every
Foo-specific value with their project's equivalents.

This file is the *family-wide* contract. Three related scaffolds
ship in the same adopter directory and are referenced from here:

- [`release-build.md`](release-build.md), build invocation,
  expected artefact list, digest set, binary-exclude rules.
- [`release-trains.md`](release-trains.md), existing scaffold,
  shared with the security family (release-train identity).
- [`pmc-roster.md`](pmc-roster.md), PMC member roster used by
  `release-vote-tally` to classify binding vs non-binding votes.
- [`site-repo.md`](site-repo.md), site-bump PR target for
  `release-announce-draft`.

## Identifiers

| Key | Value |
|---|---|
| `project_dist_name` | `foo` |
| `product_name` | *(optional)* `Apache Foo` |
| `git_upstream_remote` | `origin` |
| `release_planning_issue_template` | `<project-config>/release-planning-issue.md` |
| `release_branch_base` | `main` |
| `version_manifest_files` | `setup.cfg`, `foo/__init__.py` |
| `project_stage` | *(optional, ASF only)* `incubating` or `top-level` |
| `changelog_label_categories` | *(optional)* e.g. `kind/feature=Features`, `kind/bug-fix=Bug fixes`, `area/docs=Documentation` |

> `version_manifest_files` lists each file that carries the version.
> A `<word>` part of a path, as in
> `plugins/foo-<name>/plugin.json`, stands for any name within that one
> path segment: `release-verify-rc` checks every match, and
> `release-prepare` counts each as a version file.

> `product_name` (optional) is the human-readable name a release is
> published under: the `<product-name>` placeholder in the `release-*`
> skills and in the subject templates below, used in mail subjects, PR
> and issue titles, the announcement and the audit record.
> Unset, it defaults to the project's display name (`<PROJECT>`, from
> `project.md` → `project_name`).
> Set it when the released product is named differently from the
> project, for example a sub-product released on its own train.
> It is display text only; artefact names and dist paths use
> `project_dist_name`.

> `project_stage` (optional, ASF only) records which lifecycle stage
> *this project* is in — `incubating` for a podling, `top-level` for a
> TLP. The organization manifest publishes only the vocabulary
> (`governance_vocabulary.project_stage_vocab`); nothing there says
> which value is yours, and a disclaimer file in the release is what
> the podling check exists to detect, so the key is the only place the
> stage can be read from. `verify-rc args` adds `--podling` for
> `incubating` on its own: do not pass that flag by hand, and do not
> edit this key per candidate. Unset, the podling checks do not run
> (`verify-rc args` warns) and the JVM recipe falls back to the
> `DISCLAIMER` / `DISCLAIMER-WIP` file at the source root. Non-ASF
> adopters leave it unset.
> For `incubating`, announce-draft render always warns: it adds an `<incubation disclaimer>` placeholder when neither disclaimer wording nor the placeholder is present; a body with the placeholder gets the placeholder warning; matched wording always requires the release manager to check the final text against this release's `DISCLAIMER` / `DISCLAIMER-WIP` file because another project's or an older release's disclaimer also matches, and to confirm it is visible in the published announcement, so both warnings can appear.

> `changelog_label_categories` (optional) maps PR labels to the
> `release-prepare prep` changelog sections (*Features*, *Bug fixes*,
> *Documentation*, *Other changes*), as `LABEL=SECTION` pairs. Unset, a
> label is sorted by its words (`kind/bug-fix` → *Bug fixes*); PRs no rule
> places stay uncategorised until the RM assigns them.

> `git_upstream_remote` is the **git remote name** in the RM's local
> checkout that points at the upstream release repo (`<upstream>`), used
> by `release-rc-cut` for the RC tag push. Typical values: `origin` (when
> the RM's checkout is a direct clone of the upstream), `upstream`, or
> `apache`. Defaults to `origin` if unset; override per-invocation with
> `release-rc-cut`'s `--remote` flag.

## Backends

Four switches select the backend each skill in the family emits
commands against. See
[`process.md` § Adopter backends](../../../docs/release-management/process.md#adopter-backends)
for the dimensions.

| Key | Value | Allowed values |
|---|---|---|
| `release_dist_backend` | `svnpubsub` | `svnpubsub`, `atr`, `github-releases`, `s3`, `self-hosted` |
| `release_vote_backend` | `manual` | `manual`, `atr` |
| `release_approval_mechanism` | `dev-list-vote` | `dev-list-vote`, `github-discussion`, `pr-approval`, `maintainer-roster` |
| `release_announce_backend` | `announce-list` | `announce-list`, `github-release-notes`, `site-post`, `discord-channel` |

ASF TLPs are pinned to `dev-list-vote` (mandatory per
[`release-policy.html § release approval`](https://www.apache.org/legal/release-policy.html#release-approval))
and `announce-list` (mandatory per
[`release-policy.html § announcements`](https://www.apache.org/legal/release-policy.html#release-announcements));
`release-vote-tally` and `release-announce-draft` refuse to run an
ASF TLP release against any other value.

`release_dist_backend = atr` selects the
**[Apache Trusted Releases](https://releases.apache.org/)** platform
for the *whole* flow: the RM composes a signed candidate in ATR (which
runs the signature/checksum/license/notice/source-header checks on
upload), ATR drives the `dev@` `[VOTE]` and tabulation, and *finishing*
publishes to `dist.apache.org`. It is an ASF-only backend and an
alternative to `svnpubsub` for the same `dev-list-vote` /
`announce-list` approval and announce mechanisms. See the
[ATR release runbook](../../../docs/release-management/atr-release-runbook.md)
for the phase-by-phase flow. ATR is in beta; until a PMC ratifies it,
`svnpubsub` remains the ratified default.

`release_vote_backend` selects how the mandatory vote is *administered*:
- `manual` (default) — the RM sends the `[VOTE]` email and tallies
  replies from the mail archive by hand (the classic `svnpubsub` flow).
- `atr` — the signed artefacts are staged in ATR (Compose) so it runs the
  policy checks and then **sends and tabulates** the `[VOTE]`.
  `release_vote_backend` is ignored when `release_dist_backend = atr`,
  because ATR already owns the vote in the full flow.

> [!IMPORTANT]
> **Do not combine `release_vote_backend = atr` with
> `release_dist_backend = svnpubsub`.** It looks like a cautious middle
> step and is not one. It puts the artefacts in two places during the
> vote — SVN `dist/dev` and the ATR candidate — with nothing tying them
> together, so voters can be "voting on different bytes to one another"
> ([Staging and voting](https://releases.apache.org/docs/staging-and-voting)).
> ATR's vote template deliberately links only the ATR candidate for that
> reason, which means this combination also forces a hand-assembled
> `[VOTE]` body.
>
> Magpie ran that split for `0.1.0` and has retired it. Pick one: either
> the full ATR flow, or `svnpubsub` end to end with a `manual` vote.
>
> **Choosing ATR does not hand your artefacts to a new host.** Finish
> *commits* the approved artefacts to `dist/release` in the same Apache
> distribution SVN repository `svnpubsub` promotes into, with no manual
> SVN step
> ([Promoting to release](https://releases.apache.org/docs/promoting-to-release)).
> What changes is who performs the commit, and that the bytes voted on
> are provably the bytes published. Note also that Infra intends to
> deprecate `dist/dev`.

Non-ASF adopters set the values their workflow uses; the skills
emit backend-shaped paste-ready commands per
[spec § Per-skill specifications](../../../tools/spec-loop/specs/release-management-skills.md#per-skill-specifications).
The state-change boundaries are backend-independent.

## Distribution URLs

| Key | Value |
|---|---|
| `release_dist_url_template` | `https://dist.apache.org/repos/dist/<bucket>/foo/<version>/` |
| `archive_url_template` | `https://archive.apache.org/dist/foo/` |
| `atr_project` | *(optional; defaults to the `<project>` slug passed to the release skill)* |
| `atr_client_min_commit` | *(optional until the ATR client has a release; 7–40 hexadecimal characters)* |
| `atr_platform_url` | *(set when `release_vote_backend = atr` or `release_dist_backend = atr`; `https://releases.apache.org/` — the former `release-test.apache.org` redirects there. Static catalogue: `https://release-catalog.apache.org/`)* |
| `release_publish_command_template` | *(`svnpubsub` default; non-ASF adopters override with backend-specific command, e.g. `gh release upload <version> dist/*` for `github-releases`, `aws s3 cp --recursive dist/ s3://foo-releases/<version>/` for `s3`)* |

In `release_dist_url_template`, `<bucket>` resolves to `dev` (staging)
or `release` (promoted) depending on the lifecycle step the skill is
executing.
The `<bucket>` semantics are `svnpubsub`-shaped;
backends that have no
staging area (`github-releases` draft, `s3` versioned prefix) use
the analogous draft/promote convention and document it in
`release_publish_command_template`. When `release_vote_backend = atr`
(with `release_dist_backend = svnpubsub`), the artefacts are staged to
the `dist/dev` URL **and** uploaded to `atr_platform_url` for the
checks + vote; promotion is still `svn mv` to the `release` bucket.
With `release_dist_backend = atr`, nothing is staged in SVN:
the staging URL is the candidate's ATR page, the `[VOTE]` links the files in ATR,
and `<bucket>` only ever resolves to `release`.

`atr_project` is the ATR product slug used by every emitted ATR release, upload, check, vote, finish, and listing command.
Leave it unset for a committee with one ATR product: the release skill's `<project>` slug is used.
Set it when one committee manages several ATR products, without changing `project_dist_name`, artefact names, tags, or commit messages.
A project with `ci-automated` signing must re-render its release-candidate workflow after changing `atr_project`, because the slug is copied into that workflow.

`atr_client_min_commit` is the oldest tooling-releases-client commit allowed before a skill emits an `atr` command.
Until the client has released versions, set it to the commit that supplies the command surface the project supports; leave the template value unset to skip the check explicitly.
The pre-flight reads uv's `direct_url.json` receipt and blocks a known older or unverifiable local install.

An ASF podling (`project_stage: incubating`) stages and releases under
`incubator/foo/`, which the Incubator expects for its vote. Set
`release_dist_url_template` to
`https://dist.apache.org/repos/dist/<bucket>/incubator/foo/<version>/`,
`archive_url_template` to
`https://archive.apache.org/dist/incubator/foo/`, and `keys_file_url` to
`https://dist.apache.org/repos/dist/release/incubator/foo/KEYS`.

## Signing

| Key | Value |
|---|---|
| `keys_file_url` | `https://dist.apache.org/repos/dist/release/foo/KEYS` |
| `keys_file_branch` | *(optional; only for a `KEYS` file in a git repository whose branch contains `/`, e.g. `release/1.x`)* |
| `keyserver` | `keys.openpgp.org` |
| `rm_key_fingerprint` | *(per-RM; lives in the RM's `user.md` under `release_manager.gpg_fingerprint`)* |

The agent never reads or stores the private key half. The
fingerprint is the only signing-related value the skill consumes;
it uses the fingerprint to fetch the *public* counterpart from the
keyserver and verify that the matching public block already
appears in `KEYS` (or draft a `KEYS` diff to add it via
`release-keys-sync`).
A `keys_file_url` on GitHub (`https://github.com/<org>/<repo>/blob/<branch>/<path>/KEYS`)
is read as the first segment after `blob/` for the branch and the rest for the path,
so `KEYS` may sit in a sub-directory; set `keys_file_branch` when the branch itself contains `/`.
See
[spec § Boundary 1](../../../tools/spec-loop/specs/release-management-skills.md#boundary-1-agent-never-holds-the-rms-signing-key).

### Automated release signing (🪶 ASF-specific, optional)

Offered only when the project's organization offers it: the
organization manifest key `release_process.automated_signing`,
resolved `project.md` → organization manifest → framework default
(not offered). Of the shipped organizations only `organizations/ASF/`
sets it; the skills do not mention it to other adopters. Under
[release-signing § Automated release signing](https://infra.apache.org/release-signing.html#automated-release-signing)
an ASF project may let CI (GitHub Actions) sign the artefacts it
builds with an **Infra-provisioned key** (4096-bit RSA, signing-only,
private half never leaves infra-root) *provided that* every signed
artefact is built reproducibly, CI deploys only to a staging area, and
the release process re-validates every artefact **bit-by-bit
identical on trusted hardware** before publication. The Apache
Security Team must approve the workflow before use, and the key is
requested through an Infra Jira ticket. `release-prepare
automated-signing` walks the RM through that one-time setup (drafts
only; nothing is filed or sent by the agent).

| Key | Value | Allowed values |
|---|---|---|
| `automated_release_signing` | `off` | `off` (default; the RM signs locally), `requested` (Infra ticket open, workflow not yet approved — skills keep the local-signing flow), `enabled` (CI signs; `release-rc-cut` emits the tag push that triggers the workflow instead of local sign/stage commands, `release-verify-rc` Step 9 becomes mandatory with `--require-identical`, `release-promote` blocks without the recorded trusted-hardware validation) |
| `ci_signing_key_fingerprint` | *(unset)* | fingerprint of the Infra-provisioned public key, once it is in `KEYS` |
| `ci_release_workflow` | `.github/workflows/release-candidate.yml` | the workflow that builds, uploads to ATR (OIDC trusted publishing) and stages; template at [`projects/_template/workflows/release-candidate.yml`](workflows/release-candidate.yml) |
| `ci_signing_infra_ticket` | *(unset)* | the `INFRA-` Jira ticket that provisioned the key, for the audit log |

The agent boundary is unchanged: it holds neither the RM's key nor
the CI key, and the RM still signs the **tag** with their own key. The
`[VOTE]` is still cast on the source artefact rebuilt and compared on
a committer's own hardware.

## Vote

Applies when `release_approval_mechanism = dev-list-vote`. Other
mechanisms read their own key set (see *Approval, non-list
variants* below).

| Key | Value |
|---|---|
| `vote_dev_list` | `<dev-list>` *(e.g. `dev@foo.apache.org`)* |
| `mail_archive` | `ponymail` |
| `mail_archive_url_template` | `<mail-archive-url>` *(ASF e.g. `https://lists.apache.org/list.html?<dev-list>`)* |
| `vote_window_hours` | `72` |
| `vote_pass_rule_overrides` | *(none, uses ASF baseline: 3 binding +1 minimum, more binding +1 than -1)* |
| `vote_subject_template` | `[VOTE] Release <product-name> <version> from <version>-rcN` |
| `result_subject_template` | `[RESULT] [VOTE] Release <product-name> <version> from <version>-rcN` |
| `release_ipmc_roster_path` | `<project-config>/ipmc-roster.md` *(ASF podlings only. Keep an independent Incubator PMC roster in the same format as the project roster. The manual vote uses both lists, with the project roster for the PPMC.)* |
| `release_approver_roster_path` | `<project-config>/pmc-roster.md` *(the default when unset; read by `release-vote-tally`, `release-promote` and `release-audit-report`; non-ASF: e.g. `<project-config>/release-approvers.md`)* |
| `vote_verification_doc_url` | `https://github.com/<upstream>/blob/<version>-rcN/docs/verifying-a-release-candidate.md` — the human-readable "how to verify this RC" page; `<version>-rcN` is rendered so voters read the page at the tree under vote |
| `reproducibility_doc_url` | `https://github.com/<upstream>/blob/<version>-rcN/.apache-magpie/docs/release-management/reproducibility.md` — or the framework copy on `apache/magpie` |
| `vote_verification_skill` | `magpie-release-management:verify-rc` — the agentic one-liner the `[VOTE]` body offers voters |

Every `[VOTE]` body `release-vote-draft` produces carries a *How to
verify this candidate* section: the reproducibility record
(commit, `SOURCE_DATE_EPOCH`, sha512), the agentic one-liner
(`/<vote_verification_skill> <version>-rcN`), the two pages above,
the ATR candidate page when ATR runs the vote, and the voter-obligation
sentence from
[`release-policy.html § release approval`](https://www.apache.org/legal/release-policy.html#release-approval).
Point `vote_verification_doc_url` at a page that walks a PMC member
through fetch, signature, checksum, unpack, rebuild-and-compare, RAT and
build-and-test — the framework's own is
[`docs/release-management/manual-release-process.md` § Manual verification](../../../docs/release-management/manual-release-process.md#manual-verification--what-a-voter-runs-before-1).

The configured `vote_window_hours` is a floor per
[`release-policy.html § release approval`](https://www.apache.org/legal/release-policy.html#release-approval).
Projects may extend (e.g. `120` for a longer window) but not
shorten.

`vote_pass_rule_overrides` can only *strengthen* the baseline
(e.g. require 5 binding +1 instead of 3). Attempts to weaken the
baseline are refused by `release-vote-tally`.

When `release_vote_backend = atr`, the same `vote_*` keys apply, but the
ATR platform *sends* the `[VOTE]` (from the uploaded candidate) and
*tabulates* the replies instead of the RM doing it by hand:
`release-vote-draft` emits an `atr vote start -m <vote_dev_list>
--subject "<vote_subject_template rendered>" --body-file <atr_body_file>
--no-auto-publish <atr-project> <version>` command (with the project's
rendered vote body saved to the body file) rather than an email to paste,
and `release-vote-tally` reads ATR's
tabulation (`atr vote tabulate`) and cross-checks it against
`release_approver_roster_path`. `--no-auto-publish` keeps ATR from
publishing when the dist backend (not ATR) owns promotion. The window and
pass rule are unchanged. ATR verb/flag names may shift between releases —
the skills confirm with `atr <cmd> --help` and pass the revision under
vote explicitly as `--atr-revision`, because the body's manifest link and
the `atr vote start` command name that exact revision. The ATR project's
`policy_vote_mode` (`email` or `trusted`) decides whether the body tells
voters to reply to the thread or to vote in ATR; pass it as
`--atr-vote-mode`.
`<atr-project>` is `atr_project`, or the `<project>` slug when unset.

### Approval, non-list variants

| Mechanism | Required keys | Notes |
|---|---|---|
| `github-discussion` | `approval_discussion_repo`, `approval_discussion_category`, `approval_window_hours`, `release_approver_roster_path` | `release-vote-draft` opens the discussion; `release-vote-tally` reads reactions/replies and classifies binding-vs-non-binding against the roster. |
| `pr-approval` | `approval_pr_branch_pattern` (e.g. `release/<version>`), `approval_pr_min_approvals`, `release_approver_roster_path` | `release-vote-draft` opens a `release-<version>` PR; `release-vote-tally` reads GitHub PR approvals from roster members. |
| `maintainer-roster` | `release_approver_roster_path`, `approval_window_hours` | Off-band approval signal; the RM records signed approvals manually, the skill verifies count + roster membership. |

## Announce

Applies when `release_announce_backend = announce-list`. Other
backends read their own key set (see *Announce, non-list
variants* below).

| Key | Value |
|---|---|
| `announce_list` | `announce@apache.org` |
| `announce_cc_lists` | `<dev-list>`, `<users-list>` *(e.g. `dev@foo.apache.org`, `users@foo.apache.org`)* |
| `announce_subject_template` | `[ANNOUNCE] <product-name> <version> released` |
| `download_page_url` | `https://foo.apache.org/download/` — the project's Download Page, which the announcement links; required unless the planning issue names it or `--download-page` is passed |
| `site_repo` | `<site-repo>` *(e.g. `apache/foo-site`)* |
| `site_pr_files` | `landing-pages/site/content/en/_index.md`, `landing-pages/site/content/en/announcements/<version>.md` |

`announce@apache.org` is mandatory for ASF TLP releases per
[`release-policy.html § announcements`](https://www.apache.org/legal/release-policy.html#release-announcements).
For an ASF podling (`project_stage: incubating`), keep `announce@apache.org` and also include `general@incubator.apache.org` in `announce_cc_lists` alongside the project's dev list; `release-announce-draft` warns when it is missing.

### Announce, non-list variants

| Backend | Required keys | Notes |
|---|---|---|
| `github-release-notes` | `release_repo` (target repo for `gh release create --notes-file`) | `release-announce-draft` writes the body to the GitHub Release page; no separate site bump unless `site_repo` is also set. |
| `site-post` | `site_repo`, `site_pr_files`, `site_post_template` | Static-site post is the announcement; no mailing list send. |
| `discord-channel` | `discord_webhook_url_key` (name of secret holding the webhook URL), `discord_message_template` | The webhook URL itself never lives in this file; the skill reads it from the per-user secrets store named here. |

## Archive

| Key | Value |
|---|---|
| `archive_retention_rule` | `latest_of_each_supported_line` |

Default per
[`release-distribution`](https://infra.apache.org/release-distribution.html):
only the latest version of each supported release line stays on
`dist/release/`; older versions move to `archive.apache.org`.

How that removal happens depends on the backend. Under `svnpubsub` the RM
runs `svn mv`. Under `atr` the RM archives the release in ATR, which
updates the release catalog and removes the files from `dist/release`
itself — so no manual `svn` step, and none should be run alongside it.
Projects that enable *Auto archive prior release* have the previous
release archived in the same cycle the new one is announced.
Projects with longer support windows can name additional lines
to retain (e.g. `2.x-stable`), but cannot remove the latest-of-
each-line floor.

## Audit log

| Key | Value |
|---|---|
| `audit_log_path` | `<adopter-repo>/audit/releases/` |

`release-audit-report` appends one markdown record per release at
`<audit_log_path>/<version>.md`. The append is proposed as a PR
on the adopter repo, never committed directly.

## Category-X dependency denylist

| Key | Value |
|---|---|
| `category_x_dependencies` | *(empty for the template, populated per project)* |

The release-prepare skill refuses to advance the prep PR if any
identifier in this list appears in the dependency tree of the
target version. The list is the project's curated subset of the
[ASF licensing-howto Category-X list](https://www.apache.org/legal/resolved.html#category-x);
the broader Category-X list itself is consulted by the skill as a
fallback, but the per-project list is the source of truth for
denial. Reviewing and updating this list is the PMC's
responsibility, not the skill's.

Example shape (replace with the project's actual entries):

```yaml
category_x_dependencies:
  - "com.example:gpl-licensed-lib"   # GPL-2.0, Category-X
  - "another-pkg::cc-by-nc"          # CC-BY-NC, Category-X
```
