<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [TODO: `<Project Name>` — scope labels](#todo-project-name--scope-labels)
  - [Scope to CVE product / package-name table](#scope-to-cve-product--package-name-table)
  - [Default `packageName` and vendor](#default-packagename-and-vendor)
  - [Closing dispositions (not scope labels)](#closing-dispositions-not-scope-labels)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# TODO: `<Project Name>` — scope labels

Every tracker gets **exactly one** scope label at Step 5 of the
handling process (valid/invalid consensus landed). The scope:

- pins the tracker to one product the CVE will be allocated against;
- drives the release train the fix backports to (see
  [`release-trains.md`](release-trains.md));
- determines the milestone format (see
  [`milestones.md`](milestones.md));
- maps to the `product` / `packageName` of the CVE record and the exact
  names used for the project's own integrations (see the table below).

TODO: list the project's scope labels, one row per label. If a report
affects more than one scope, the `security-issue-sync` skill surfaces
this as a blocker and the triager splits the report into per-scope
trackers.

## Scope to CVE product / package-name table

| Tracker scope label | CVE product | CVE container `packageName` | Own integration names | Collection URL |
|---|---|---|---|---|
| TODO: e.g. `foo` | TODO: e.g. `Apache Foo` | TODO: e.g. `apache-foo` | TODO: exact phrases separated by semicolons; `none` or empty | TODO: e.g. `https://pypi.python.org` |

*Own integration names* are case-insensitive exact phrases that may name an ASF project inside this package without treating it as another project's vulnerability,
for example `Kafka provider`; `Kafka hook`; `Hive operator` when the declared package identifiers include `kafka` or `hive`.
The guard flattens these cells across the table and ignores an empty cell or the literal `none`.
Each phrase must name exactly one ASF project and have some declared `packageName` that names the project.
After removing that project name (with optional `Apache`), at least one word must remain and every remaining space- or hyphen-separated word must be from this closed list (singular or plural as shown): provider(s), hook(s), operator(s), sensor(s), plugin(s), integration(s), adapter(s), extension(s), trigger(s), transfer(s), backend(s), executor(s).
Surrounding punctuation such as a trailing colon is ignored.
Possessive aliases are refused.
Spell the ASF project name with the detector's case-sensitive spelling in this table;
after validation, matching the whole alias in content is case-insensitive.
Reword or remove a guardrail hit by default;
list an alias only for the project's own package component; the closed list excludes the other project's server, broker, client library, connector, releases and issues.
An adopter whose own package is a client wrapper can use the existing `packageName`-derived `<Name> <package part>` rule.

## Default `packageName` and vendor

- `vendor`: TODO — usually from the `project.md → Identity` block.
- Default `packageName` for untagged / uncertain reports: TODO.

These defaults are declared in [`project.md`](project.md) under
*Identity* and *CVE tooling*; the CVE-JSON generator reads them from
there.

## Closing dispositions (not scope labels)

`invalid`, `not CVE worthy`, `duplicate`, and `wontfix` are **closing
dispositions**, not scope labels. They are set at Step 5 or Step 6
of the process when the tracker leaves the flow without a CVE. They
do not imply a product and never end up in the CVE-tool product
field. These are part of the generic lifecycle — see
[`../../tools/github/labels.md`](../../../tools/github/labels.md).
