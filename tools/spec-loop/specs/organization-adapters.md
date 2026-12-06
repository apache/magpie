<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Organizations (governance + backend defaults grouped per org)
status: experimental
kind: feature
mode: infra
source: >
  Extends project-agnosticism.md and adapters.md. An organization groups the governance vocabulary and capability→backend
  defaults shared by every project under one governing body (foundation,
  company, maintainer collective), so those defaults live once instead of
  being copied into each project's manifest. Implemented under
  organizations/ (organizations/ASF/, organizations/independent/,
  organizations/_template/).
acceptance:
  - An organization's shared defaults (governance vocabulary + capability
    bundle + infra values) live in organizations/<org>/organization.md,
    not duplicated across each project's project.md.
  - A project selects its organization with a single key
    (organization:<org> in project.md) and inherits the rest.
  - Config resolves project.md -> organizations/<org>/ -> framework
    default, first hit wins; skills never branch on the organization,
    except to gate a surface marked as one organization's own.
  - A new organization can be authored from
    organizations/_template/ without editing any skill body.
---

## What it does

Introduces a configuration layer **between** a single project's
`<project-config>/` and the framework defaults. An **organization** captures what a governing organization makes default for all
its projects:

- **governance vocabulary** — what the governing body is called
  (`<governance-body>`), how contributors are admitted
  (`contributor_intake`: ICLA / DCO / none), the project-lifecycle
  stages (`<project-stage>`), role names; and
- **capability→backend bundle + infrastructure values** — which tool
  adapter fulfils each capability (CVE authority, mail archive, project
  metadata, forwarder, …) and the concrete URLs / addresses those
  backends use.

This removes the duplication whereby every ASF project re-declared the
identical "ASF default" values in its own `project.md`.

## Where it lives

- `organizations/README.md` — the entity overview.
- `organizations/ASF/` — the reference organization (Apache Software
  Foundation defaults: PMC governance, Vulnogram, PonyMail,
  `apache-projects-mcp`, ASF-security forwarder, `*.apache.org` infra).
- `organizations/independent/` — the no-formal-org baseline (DCO, GHSA,
  GitHub Releases, no list/forwarder/metadata backends); inherited by
  `projects/non-asf-example/`.
- `organizations/_template/` — authoring skeleton.
- `tools/dev/check-skill-source-drift.py` and
  `.github/workflows/skill-source-drift.yml` — the weekly check of every
  curated `organizations/*/skill-sources.md` against its source (#2040).
- Resolution contract: `AGENTS.md` §"Configuration resolution order".
- The project-manifest template that names the organization,
  `plugins/magpie-setup/templates/project.md` (`projects/_template/` links to
  that directory since #1410), marks the org-level rows (CVE authority,
  project metadata, …) as inherited from `organizations/<org>/organization.md`.
- The framework's own published configuration,
  `.apache-magpie-overrides/project.md`, declares `organization: ASF` and so
  exercises the ASF profile on this repository (#1412).
- Path exempted from placeholder / asf-coupling lint via
  `ALLOWLIST_PATHS += "organizations/"` in `skill-and-tool-validator`.

## Behaviour & contract

- A project names its organization once: `organization: <org>` in
  `<project-config>/project.md` (default `independent`).
- Every placeholder and dotted config key resolves
  `project.md → organizations/<org>/organization.md → framework default`,
  first hit wins. This is the only inheritance in the config model.
- Skills do **not** read the `organization:` key to pick a backend or a
  value; they read capability keys (`cve_authority.tool`,
  `archive_system.kind`, `<governance-body>`, …) and take the first value
  the chain yields.
- **The one exception is a surface that exists only for one
  organization's services (#1796, #1798).** Such a surface is marked
  (`**Organization:** ASF` on the tool, or a *Scope — `organization: ASF`*
  note on the doc) and gated on an explicit `organization: ASF` in the
  resolved `project.md`, never inferred from a capability value:
  `security-issue-sync`'s dashboard mode (Step D0) and the
  `magpie-asf-security-dash` CLI (exit `3` otherwise, before the cookie or
  network is touched; HTML comments and fenced examples are ignored when
  reading the key), `permission-audit --organization` (PonyMail
  read-tool recommendations only for `ASF`, none for the Vulnogram fetch since #2079, as passed
  by setup verify), `dependency-license-audit`'s `asf` default policy
  (`allowlist` for every other project), `workflow-optimization`'s
  GitHub Actions Policy / `.asf.yaml` / `creation_cap` checks (or, with no
  project config, an `apache` repository owner), and the `asf-security`
  forwarder, `tools/gmail/asf-relay.md` and `ponymail-archive.md`.
  An unset or `TODO` organization is not `ASF`.
- **Setup settles the organization before sourcing its values (#1779).**
  It proposes `ASF` only on evidence — a GitHub remote under `apache/`, a
  root `.asf.yaml`, or a Subversion URL under `https://svn.apache.org/`
  from `magpie-vcs probe` — and otherwise asks, never defaulting to `ASF`;
  a non-ASF project inherits no `apache.org` address, no `cna_private_*`
  field and never the ASF CNA's UUID.
- **Org-wide security values live in the organization (#1745, #1779).**
  The ASF manifest carries the ASF CNA's single UUID
  (`cve_authority.vulnogram.asf_org_id`, the `assignerOrgId` of every
  Apache record, used only by the generated CVE JSON and never for
  allocation), which replaced the per-project `asf_org_id` row of the
  project template, and `security_inbox.cve_tool_senders:
  [security@apache.org]`, the organization-wide CVE bookkeeping sender.
  It also sets `security_inbox.bcc_private_list: true` (`false` in
  `independent`), so when a project has no dedicated security list its
  reporter drafts Bcc the project's `private_list`, never To or Cc
  (`security_management/shared/recipients.py`, #2409).
  A project list replaces, never merges with, an organization list, so a
  project override repeats the inherited entries.
- **Curated skill sources are checked against their source weekly (#2040).**
  An organization's `skill-sources.md` pins each source to a tag and may
  carry a catalogue between `BEGIN` / `END SKILL-SOURCE CATALOGUE` markers
  listing every skill the source ships, its install status (`pinned`,
  `untagged`, `single-file`, `draft`) and the agent marketplaces that list
  it.
  The ASF adapter catalogues every skill under `apache/incubator`'s
  `tools/skills/`, and since the Incubator tags each skill on its own, each
  pinned skill is its own descriptor pinned to its own `<skill>-<version>` tag,
  with the id `apache-incubator-<skill>`. A descriptor may record the
  source's agent marketplace name (`marketplace: apache-incubator`), so a
  skill installs as `<skill>@<marketplace>`.
  When a curated pin moves, `setup update` Step 6f tells each project that
  trusts the source: `setup_preflight.skill_sources pins` compares the
  trust list with the catalogue the new snapshot carries (`moved`,
  `same`, `tag-moved`, `adopter-ahead`, `not-comparable`, `not-curated`,
  `declined`), and on the operator's yes the skill stages the new `ref`
  and anchor (`commit`, or `sha512` for an archive) in the trust list and
  the sources lock, never committing, and fetches nothing from it until the
  bump is committed and `setup skill-sources` verifies it. The catalogue is
  the snapshot's, or the adopter-local organization's under
  `.apache-magpie-overrides/organizations/<org>/`.
  A no is recorded under `skill_source_pins` in `reconciled.json`, so the
  same bump is not proposed again until the curated ref moves past it.
  `tools/dev/check-skill-source-drift.py` reads each GitHub source through
  the REST API and reports added, removed or re-laid-out skills, a pin
  whose tag no longer resolves to the recorded commit, a newer or first tag,
  and a marketplace column that disagrees with the source's catalogs; it is
  read-only and exits `0` in sync, `1` on drift and `2` when it could not run.
  The weekly `skill-source-drift` workflow runs it and keeps one issue open
  while there is drift, closing it once a run finds everything in sync.
- An organization declares only org-wide values. Per-project
  values (security-list address, scope labels, product name, roster,
  tracker label/body-field vocabulary) stay in `project.md`.
- The `organizations/ASF/organization.md` keys mirror the namespaces of
  the project manifest's *Security workflow configuration* section so
  resolution is mechanical.
- Organization smoke coverage should exercise more than one family. At
  minimum, a non-ASF profile must be able to drive security intake
  backend selection, release backend selection, and contributor-governance
  defaults without editing skill bodies.

## Out of scope

- Removing the ASF default *values* from the project-manifest template
  (now `plugins/magpie-setup/templates/project.md`; the reflow to actually
  inherit) — a follow-up change.
- Making the `asf:false` skill families fully agnostic (moving residual
  PMC/ICLA/incubator vocabulary behind placeholders) — a follow-up.
- Replacing the per-family `asf: true/false` metadata with an optional
  family-level `organization:` scope — a follow-up.
- Any runtime fetch/install of externally-defined adapters (discovery
  only; see PRINCIPLES §14).

## Acceptance criteria

- An organization's shared defaults live in
  `organizations/<org>/organization.md`, not duplicated per project.
- `organization: <org>` in `project.md` selects the adapter.
- Resolution is `project.md → organization → framework default`,
  first hit wins; no skill branches on the organization except to gate a
  surface marked as that organization's own, and such a gate stops for an
  unset or `TODO` organization.
- A new organization can be authored from `organizations/_template/` with
  no skill edits.
- Smoke fixtures cover security intake, release backend, and contributor
  governance defaults for at least one non-ASF profile.

## Validation

```bash
# Validator passes; organizations/ is allowlisted so ASF terms inside
# organizations/ASF/ do not trip the placeholder / asf-coupling checks.
uv run --project tools/skill-and-tool-validator skill-and-tool-validate

# Doc + link + placeholder hooks green on the new files.
prek run --files organizations/**/*.md docs/vendor-neutrality.md AGENTS.md
```

Manual resolution check: a `project.md` with `organization: ASF` and a
key omitted resolves to the ASF adapter value; `organization: independent`
resolves to the baseline.

Adapter layout is enforced: `validate_organization_structure` in
`tools/skill-and-tool-validator` requires every `organizations/<org>/`
directory except `_template` to contain `README.md` and `organization.md`.
Omitting either results in a HARD violation, so an incomplete adapter fails
the validator before any skill can resolve against it. It is not a separate
command — the check runs inside the top-level `skill-and-tool-validate`
sweep above.

Manifest *content* is enforced too: `validate_organization_manifests`
requires every `organization.md` to declare each key the template's
uncommented `yaml` blocks declare — the organization identity and the
governance vocabulary, `null` allowed — and `organization_identity.id` to
match the directory name. The template's capability bundle is commented
out, so its keys stay optional and fall through. An omitted required key is
a HARD violation instead of a silent fall-through to the framework default.

Organization *references* are enforced alongside it: every `organization:`
value — in a skill's `SKILL.md` frontmatter, a tool README's
`**Organization:**` line, a skill-source descriptor, and a
`skills/<name>/source.md` pointer — must name a directory under
`organizations/` (`known_organizations()`, which excludes `_template`).
A typo or a dangling adapter name is therefore a HARD violation rather than
a silent fall-through to the framework default.

## Known gaps

- **`skill-sources.md` is outside the required set.** All three in-tree
  adapters carry one, `organizations/_template/skill-sources.md` tells
  authors to keep the file with an empty list when the organization curates
  nothing, and the validator globs `organizations/*/skill-sources.md` when
  collecting source descriptors — but the filename is absent from
  `_ORG_REQUIRED_FILES`, so an adapter that drops it is still structurally
  valid.
  <!-- gap-closes-when: none (narrative) -->
- **The `_template` authoring path is not covered by an eval.** `ASF` and
  `independent` are the only adapters in the tree, and no eval exercises
  authoring a fresh organization from `organizations/_template/`, so the
  "new organization with no skill edits" criterion rests on the two in-tree
  examples rather than on a test.
  <!-- gap-closes-when: none (narrative) -->
