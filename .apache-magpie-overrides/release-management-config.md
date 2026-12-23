<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Apache Magpie: release-management configuration](#apache-magpie-release-management-configuration)
  - [Identifiers](#identifiers)
  - [Backends](#backends)
  - [Distribution URLs](#distribution-urls)
  - [Signing](#signing)
  - [Vote](#vote)
  - [Announce](#announce)
  - [Archive](#archive)
  - [Audit log](#audit-log)
  - [Category-X dependency denylist](#category-x-dependency-denylist)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Apache Magpie: release-management configuration

Magpie's **own** release-management config (Magpie self-adopts the
framework — see [`.apache-magpie.lock`](../.apache-magpie.lock)).
This is the live config the `release-*` skills read for a Magpie
release, not a scaffold. The adopter template lives at
[`projects/_template/release-management-config.md`](../plugins/magpie-setup/templates/release-management-config.md);
this file is that template filled with Magpie's values.

Magpie is an **ASF Top-Level Project** (established by Board
resolution — [`MISSION.md`](../MISSION.md)), so it is pinned to the
mandatory ASF approval + announce mechanisms (`dev-list-vote`,
`announce-list`).

> [!IMPORTANT]
> **ATR is the release backend. There is no hybrid.** Both concerns now
> run on the [ATR platform](../docs/release-management/atr-release-runbook.md):
> - **`release_dist_backend = atr`** — the RC is staged in ATR and only
>   there. **Finish** commits the approved artefacts to
>   `dist/release/magpie/` on `dist.apache.org`, so SVN remains the
>   durable, canonical home of *published* releases; what changes is that
>   ATR performs the commit rather than the RM running `svn mv`.
> - **`release_vote_backend = atr`** — ATR runs the signature / checksum /
>   licence / source-header checks and **sends and tabulates** the `dev@`
>   `[VOTE]` against the same candidate.
>
> **`dist/dev` is not used.** The artefacts exist in exactly one place
> during a vote. This is the substantive change from the previous hybrid,
> and it is what resolves the provenance objection that stalled `0.1.0`:
> the bytes voted on are the bytes ATR commits to `dist/release`, with the
> checksum recorded alongside and no human step in between. Under the old
> split, the `[VOTE]` pointed at the SVN copy while the checks ran against
> the ATR copy, and nothing tied the two together.
>
> **Why the hybrid is gone.** It was never a maturity hedge that beta
> retired; it was a misreading. ATR's model has one staging location by
> design, and Infra wants `dist/dev` deprecated — it is a large part of why
> `dist` has grown to a terabyte. Staging *from* `dist/dev` is supported
> only to ease migration, and Tooling advise against using it. Settled in
> [#1182](https://github.com/apache/magpie/issues/1182).
>
> **Governance.** Adopting ATR as the dist backend was stated to need a PMC
> ratification vote on `dev@`. Every technical precondition is now met and
> recorded in #1182; the `dev@` ratification is the remaining governance
> step and this file describes the policy that vote adopts.
## Identifiers

| Key | Value |
|---|---|
| `project_dist_name` | `magpie` |
| `product_name` | `Apache Magpie` |
| `project_stage` | `top-level` |
| `upstream` | `apache/magpie` |
| `git_upstream_remote` | `upstream` |
| `release_planning_issue_template` | *(none — uses the `release-prepare` default template)* |
| `release_branch_base` | `v{X}-{Y}-stable` |
| `version_manifest_files` | `pyproject.toml`, `uv.lock`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `plugin.json` (Agent Plugins 1.0), `.codex-plugin/plugin.json`, every generated `plugins/magpie-<name>/.claude-plugin/plugin.json`, and every generated Codex manifest `plugins/magpie-<family>/.codex-plugin/plugin.json` |

`release_branch_base` is a template resolved from the release version
(`0.9.0` → `v0-9-stable`); `release-prepare` and `release-rc-cut` expand
`{X}` and `{Y}` for each release, so patch releases on `0.9.x` resolve to
`v0-9-stable` without editing config when `1.0` opens its own line.

`pyproject.toml`'s `project.version` is the **single authority** for the
framework version; every other file above mirrors it verbatim, including a
`.devN` suffix (between releases the manifests read the line's next version with a stamp:
`1.0.0.dev<YYYYMMDDHHMM>` on `main` after the `0.9` cut, `0.9.1.dev<YYYYMMDDHHMM>` on `v0-9-test` after `0.9.0`). Keeping one identical string across every manifest is what lets
the Step 2a bump work as a single literal search/replace.

The dev suffix is a **UTC timestamp that moves when adopters need to pick work
up**, not a constant carried between releases. The marketplace is served from
`main`, so adopters install dev versions directly, and `claude plugin update`
compares version strings — a frozen suffix makes it a silent no-op no matter
how far the installed copy has drifted. Minute resolution keeps two bumps on
the same day distinct; UTC keeps the ordering honest across contributors'
timezones.

Bumping is deliberate, not per-PR: do it before pointing adopters at
`claude plugin update`, before announcing a change they should take, or when
merged work has piled up behind a stale stamp. Requiring it of every PR would
only put contributors in conflict over one line.

```bash
sed -i '' "s/^version = .*/version = \"1.0.0.dev$(date -u +%Y%m%d%H%M)\"/" pyproject.toml  # the branch's next version
magpie-python tools/dev/check-family-plugins.py --fix
uv lock
```

See
[`docs/setup/marketplace.md`](../docs/setup/marketplace.md) (*Versioning*).

`uv.lock` is the one entry `--fix` does **not** touch: it carries the version
because it locks this workspace's own package, and it is refreshed by
`uv lock` (which the Step 2a bump runs), not by the manifest propagation below.

The version flows outward in two hops, neither of them hand-edited:

1. `pyproject.toml` → the three ecosystem manifests
   (`.claude-plugin/plugin.json`, the Agent Plugins 1.0 `plugin.json`,
   `.codex-plugin/plugin.json`);
2. `.claude-plugin/plugin.json` → every generated
   `plugins/magpie-<name>/.claude-plugin/plugin.json` manifest, every
   generated `plugins/magpie-<family>/.codex-plugin/plugin.json`
   manifest, and the family entries in `.claude-plugin/marketplace.json`,
   which also inherit `author`, `homepage`, `repository`, and `license`.

So a bump is one edit plus one command:

```bash
# edit project.version in pyproject.toml, then:
magpie-python tools/dev/check-family-plugins.py --fix
```

`tools/dev/check-family-plugins.py` also runs as a prek hook in `--fix` mode:
any manifest or marketplace entry left behind at the previous version is
regenerated in place and the run fails until the corrected file is staged, so a
missed propagation cannot reach a release.

## Backends

| Key | Value | Allowed values |
|---|---|---|
| `release_dist_backend` | `atr` | `svnpubsub`, `atr`, `github-releases`, `s3`, `self-hosted` |
| `release_vote_backend` | `atr` | `manual`, `atr` |
| `release_approval_mechanism` | `dev-list-vote` | `dev-list-vote`, `github-discussion`, `pr-approval`, `maintainer-roster` |
| `release_announce_backend` | `announce-list` | `announce-list`, `github-release-notes`, `site-post`, `discord-channel` |

As an ASF TLP, Magpie is pinned to `dev-list-vote` (mandatory per
[release-policy § release approval](https://www.apache.org/legal/release-policy.html#release-approval))
and `announce-list` (mandatory per
[release-policy § announcements](https://www.apache.org/legal/release-policy.html#release-announcements)).

`release_dist_backend = atr` drives compose / check / vote / **finish**
through the ATR platform, which commits the approved artefacts to
`dist/release/` on `dist.apache.org`; see the
[ATR release runbook](../docs/release-management/atr-release-runbook.md).
The `svnpubsub` value remains available for adopters who stage and promote
by hand with `svn mv`; see the
[`svnpubsub` runbook](../docs/release-management/svn-release-runbook.md).
Magpie no longer uses it.

`release_vote_backend` selects how the mandatory `dev-list-vote` is
*administered*, independently of where the artefacts are hosted:
- `manual` — the RM sends the `[VOTE]` email by hand and tallies replies
  from the mail archive (the classic flow the `svnpubsub` runbook
  describes).
- `atr` — the signed artefacts are staged in ATR (Compose) so it runs the
  automated policy checks and then **sends and tabulates** the `[VOTE]` on
  `dev@`. With `release_dist_backend = atr` this is one continuous flow:
  the candidate that was checked is the candidate voted on and the one
  Finish publishes.

## Distribution URLs

| Key | Value |
|---|---|
| `release_dist_url_template` | `https://dist.apache.org/repos/dist/<bucket>/magpie/<version>/` |
| `archive_url_template` | `https://archive.apache.org/dist/magpie/` |
| `atr_project` | `magpie` |
| `atr_client_min_commit` | `51f1a8c7` *(client command baseline for Magpie 0.9.0)* |
| `atr_platform_url` | `https://releases.apache.org/` *(used whenever `release_vote_backend = atr` or `release_dist_backend = atr`; the former `release-test.apache.org` redirects here. Static catalogue: `https://release-catalog.apache.org/`)* |

On `release_dist_backend = atr`, `<bucket>` only ever resolves to
`release`: the candidate lives in ATR while it is voted on, and **Finish**
publishes to `dist/release/magpie/<version>/`. Nothing is written to
`dist/dev/`.

The `dev` bucket in the template above applies to the `svnpubsub` backend,
where `<bucket>` is `dev` during the vote and `release` after `svn mv`.

`atr_client_min_commit` is the oldest tooling-releases-client commit allowed before a skill emits an `atr` command.
The pre-flight reads uv's `direct_url.json` receipt and blocks a known older or unverifiable local install.

## Signing

| Key | Value |
|---|---|
| `keys_file_url` | `https://dist.apache.org/repos/dist/release/magpie/KEYS` |
| `keyserver` | `keys.openpgp.org` |
| `rm_key_fingerprint` | *(per-RM; lives in the RM's `user.md` under `release_manager.gpg_fingerprint`)* |

The RM signs each artefact and the public key must be in `KEYS` and
registered in the ATR platform, which validates candidate signatures
during Compose — see the ATR runbook, Step B. The agent never holds the
private key half.

`keys_file_url` resolves under `dist/release/`, which is where it belongs:
`KEYS` is long-lived project metadata rather than a release artefact, and
it must never be staged under `dist/dev/`.

ATR can also manage the committee `KEYS` file itself once the RM loads
their key into ATR — an opt-in on the committee configuration page. Magpie
has not enabled it; the RM commits `KEYS` to SVN via
[`release-keys-sync`](../plugins/magpie-release-management/skills/keys-sync/SKILL.md). Worth
revisiting now that `release_dist_backend = atr`, since it would remove
the last hand-run `svn commit` from the release flow.

## Vote

| Key | Value |
|---|---|
| `vote_dev_list` | `dev@magpie.apache.org` |
| `mail_archive` | `ponymail` |
| `mail_archive_url_template` | `https://lists.apache.org/list.html?dev@magpie.apache.org` |
| `vote_window_hours` | `72` |
| `vote_pass_rule_overrides` | *(none — ASF baseline: ≥3 binding +1, more +1 than -1)* |
| `vote_subject_template` | `[VOTE] Release Apache Magpie <version> from <version>-rcN` |
| `result_subject_template` | `[RESULT] [VOTE] Release Apache Magpie <version> from <version>-rcN` |
| `release_approver_roster_path` | `<project-config>/pmc-roster.md` |
| `vote_verification_doc_url` | `https://github.com/apache/magpie/blob/<version>-rcN/docs/release-management/manual-release-process.md#manual-verification--what-a-voter-runs-before-1` |
| `reproducibility_doc_url` | `https://github.com/apache/magpie/blob/<version>-rcN/docs/release-management/reproducibility.md` |
| `vote_verification_skill` | `magpie-release-management:verify-rc` |

`vote_window_hours` is a floor per
[release-policy § release approval](https://www.apache.org/legal/release-policy.html#release-approval).
The ≥72h window and the binding-vote rule are backend-independent; when
`release_vote_backend = atr` the platform sends the `[VOTE]` to
`vote_dev_list` and tabulates replies, but the window and rule are
unchanged (ATR *drives* the mandatory `dev@` vote, it does not replace the
PMC's binding decision).
With `release_dist_backend = atr` the `[VOTE]` body points voters at the candidate in ATR for downloads,
not at an SVN `dist/dev/` staging URL.

## Announce

| Key | Value |
|---|---|
| `announce_list` | `announce@apache.org` |
| `announce_cc_lists` | `dev@magpie.apache.org` |
| `announce_subject_template` | `[ANNOUNCE] Apache Magpie <version> released` |
| `download_page_url` | `https://magpie.apache.org/downloads/` |
| `site_repo` | `apache/magpie-site` |
| `site_pr_files` | `src/data/versions.json` |

`announce@apache.org` is mandatory for the TLP announcement per
[release-policy § announcements](https://www.apache.org/legal/release-policy.html#release-announcements).

## Archive

| Key | Value |
|---|---|
| `archive_retention_rule` | `latest_of_each_supported_line` |

Standard default per
[release-distribution](https://infra.apache.org/release-distribution.html):
only the latest version of each supported line stays on
`dist/release/magpie/`; superseded versions move to
`archive.apache.org`.

## Audit log

| Key | Value |
|---|---|
| `audit_log_path` | `audit/releases/` |

`release-audit-report` appends one markdown record per release at
`audit/releases/<version>.md`, proposed as a PR — never committed
directly.

## Category-X dependency denylist

| Key | Value |
|---|---|
| `category_x_dependencies` | *(empty — no known Category-X dependencies)* |

The [ASF Category-X list](https://www.apache.org/legal/resolved.html#category-x)
is the fallback; this per-project list is the source of truth for
denial and is the PMC's responsibility to maintain.
