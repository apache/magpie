<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Tool: GitHub Advisory Database](#tool-github-advisory-database)
  - [URLs and endpoints](#urls-and-endpoints)
  - [Operations](#operations)
    - [Read a record by GHSA ID](#read-a-record-by-ghsa-id)
    - [Find records by CVE ID](#find-records-by-cve-id)
    - [Query by package and version](#query-by-package-and-version)
  - [Confidentiality and embargo boundaries](#confidentiality-and-embargo-boundaries)
  - [When to use another tool](#when-to-use-another-tool)
  - [Per-project configuration](#per-project-configuration)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Tool: GitHub Advisory Database

This adapter implements `contract:security-cross-ref` using the [GitHub Advisory Database](https://github.com/advisories).
It reads published advisory records, resolves GHSA and CVE aliases, and checks affected package versions.

## URLs and endpoints

| Purpose | Endpoint / URL | Method |
|---|---|---|
| Public web UI | `https://github.com/advisories` | Browser |
| Read a record by GHSA ID | `https://api.github.com/advisories/{ghsa_id}` | `GET` |
| Find records by CVE ID or package | `https://api.github.com/advisories` | `GET` |

## Operations

All operations run as read-only `gh api` requests through `vetted-op-read`.
`ghsa-get` returns one advisory object, and `ghsa-find-cve`, `ghsa-list-package`, and `ghsa-query-packages` each return an array of pages, each an array of advisories.
The policy's `[callers]` table must grant the caller each operation it uses.
Run each one bare, as the whole command line, so it runs outside the sandbox.
`--save <name>` writes the result to a file and prints its path as `saved`; read that file with `jq` in a second command, shown below as `<saved>`.
No skill uses these operations yet.

### Read a record by GHSA ID

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <caller> --save advisory.json ghsa-get GHSA-7rjr-3q55-vv33
jq '{ghsa_id, cve_id, identifiers, summary}' <saved>
```

The record's `identifiers[]` and `cve_id` fields give GHSA and CVE aliases.
Use OSV for aliases from other databases, such as PYSEC, RUSTSEC, and GO.
Each entry in `vulnerabilities[]` gives the package in `package.name` and `package.ecosystem`, the `vulnerable_version_range`, and the `first_patched_version` when available.

### Find records by CVE ID

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <caller> --save advisories.json ghsa-find-cve CVE-2021-45046
jq '.[][] | {ghsa_id, cve_id, identifiers, summary, withdrawn_at}' <saved>
```

Both ID lookups can find published unreviewed advisories.
The CVE lookup includes withdrawn advisories because they can explain why a CVE has no live GHSA.
Check `withdrawn_at` to tell whether an advisory was withdrawn.

### Query by package and version

Both package operations require a final `advisory_type` argument.
For a package check, make two requests with the same package arguments, one with `reviewed` and one with `malware`.
GitHub defaults to `reviewed` and accepts only one type per request.
Malware advisories cover packages published to do harm, and OSV returns them as `MAL-` records.
Package lookups exclude withdrawn and unreviewed advisories.
An empty result does not establish that a version is safe.
Use `.[][]` to iterate over advisories across all pages.

GitHub matches package names case-sensitively when a version is present, and for PyPI it keeps `-`, `_` and `.` apart.
Advisories for one package can use several spellings, so a single spelling can miss some of them.
`ghsa-list-package` takes no version and ignores case, and for a PyPI name it also asks for the name with each separator throughout.
A spelling that mixes separators in another way can still be missed.
Use it first to read the spellings of the package, leaving out other packages in the same records.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <caller> --save package-reviewed.json ghsa-list-package jinja2 PyPI reviewed
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <caller> --save package-malware.json ghsa-list-package jinja2 PyPI malware
```

Run the filter on each saved file.

```bash
jq -r --arg package jinja2 'def key: ascii_downcase | gsub("[-_.]+"; "-");
  [.[][] | .vulnerabilities[].package.name | select(key == ($package | key))] | unique[]' <saved>
```

Outside PyPI, separators are part of the name: leave out the `gsub` there.

Then query the requested version with the supplied spelling and any others found in either result.
For example, query both `jinja2` and `Jinja2` for version `2.11.2`.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <caller> --save affected-reviewed.json ghsa-query-packages jinja2@2.11.2,Jinja2@2.11.2 PyPI reviewed
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <caller> --save affected-malware.json ghsa-query-packages jinja2@2.11.2,Jinja2@2.11.2 PyPI malware
```

Run the filter on each saved file.

```bash
jq '.[][] | {ghsa_id, identifiers, vulnerabilities}' <saved>
```

Pass one `name@version` or a comma-separated list of up to 100 entries in the same ecosystem.
A list too long for one request URL is refused; split it.
Scoped npm names use the same form, for example `@scope/name@1.0.0`.

For some other ways to write a package or a release, GitHub leaves advisories out, often all of them, and returns no error.
The operation refuses the forms below, so that they do not look like "not affected".
It checks only the form: a branch or a tag that is named like a release is still sent.

| Ecosystem | Write it like | Refused |
|---|---|---|
| PyPI | `requests@2.31.0` | a local build (`1.13.0+cu117`) |
| npm | `@scope/name@1.2.0` | a tag (`latest`) |
| Go | `golang.org/x/net@v0.17.0` | a branch such as `master` |
| crates.io, NuGet, Hex, Pub | `tokio@1.2.0` | a leading `v` |
| RubyGems | `nokogiri@1.13.0` | a platform (`1.13.0-x86_64-linux`) |
| Packagist | `laravel/framework@8.0.0` | a leading `v`, `dev-` branches, `+` metadata |
| GitHub Actions | `actions/checkout@v4.2.0` | a folder of the repository, a branch such as `main`, a commit, a moving tag (`v4`) |
| SwiftURL | `github.com/vapor/vapor@4.0.0` | a leading `v`, `https://`, `.git` |

Maven versions are sent as given.

## Confidentiality and embargo boundaries

Queries go to the public GitHub API with the user's own `gh` login, so GitHub can log them and tie them to the account.
OSV lookups are unauthenticated.
Follow [`AGENTS.md`](../../AGENTS.md) and [`PRINCIPLES.md §16`](../../PRINCIPLES.md#16-tracker-identifiers-are-public-safe-tracker-contents-are-not).

- **Safe to query**
  - Public upstream release package names and versions, including released dependencies.
  - Published vulnerability identifiers, including public CVE and GHSA IDs.
- **Never send**
  - GHSA IDs of draft or private repository advisories.
  - Private commit hashes, including hashes from embargoed forks or private reproducer branches.
  - Unallocated or private security-tracker references, draft CVE summaries, or private vulnerability descriptions.
  - Private file paths, reporter identities, or embargoed code snippets.

## When to use another tool

- Use [OSV](../osv/) for public commit lookups (`osv-query-commit`), more alias types, or ecosystems outside GitHub's coverage.
- Use [CVE.org](../cve-org/) to verify authoritative CVE publication status.
- Use [Vulnogram](../cve-tool-vulnogram/) to allocate CVE IDs or edit draft records.

## Per-project configuration

In [`<project-config>/project.md`](../../plugins/magpie-setup/templates/project.md#security-cross-reference), set:

```yaml
security_cross_ref:
  tool: ghsa
  ecosystem: PyPI
```

Package lookups use the same `[values] ecosystems` list in the vetted-ops policy as OSV.
The GitHub Advisory Database supports `PyPI`, `Maven`, `npm`, `Go`, `crates.io`, `NuGet`, `RubyGems`, `Packagist`, `Hex`, `Pub`, `GitHub Actions`, and `SwiftURL`.
A configured ecosystem outside that list is refused.
