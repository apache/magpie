<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-sync — Guardrail check inputs

Read by the [Guardrails](SKILL.md#guardrails) `check` in `SKILL.md` and by step 4b of [`bulk-mode.md`](bulk-mode.md).
Guardrails `check` also takes the project's `own_names`, `own_packages` and `own_integration_names`.

## Template markers

A template marker left in an email is any of `[Inline addition for this report]`, `HERE … FOLLOWS`, a leading `TODO`, `[ALL CAPS SLOT]` or `<Placeholder>`.

## Own integration-name aliases

Apply these rules whenever Guardrails `check` or the bulk state summary receives `own_integration_names`.
`own_packages` are the `packageName` values from [`scope-labels.md`](../../../../<project-config>/scope-labels.md), and `own_integration_names` are that table's exact integration phrases.

Flatten the exact integration phrases across the `scope-labels.md` table, splitting semicolon-separated phrases;
an empty cell or the literal `none` contributes no phrase.
Every phrase must name exactly one ASF project and have some declared `own_packages` entry that names the project.
After removing that project name (with optional `Apache`), at least one word must remain and every remaining space- or hyphen-separated word must be from this closed list (singular or plural as shown): provider(s), hook(s), operator(s), sensor(s), plugin(s), integration(s), adapter(s), extension(s), trigger(s), transfer(s), backend(s), executor(s).
Surrounding punctuation such as a trailing colon is ignored.
Possessive aliases are refused.
Spell the ASF project name with the detector's case-sensitive spelling in the configuration;
after validation, matching that whole alias in content is case-insensitive.

Reword or remove a guardrail hit by default.
Add an exact alias only when the phrase names the project's own integration — a package component such as a provider, hook or operator;
the closed list excludes the other project's server, broker, client library, connector, releases and issues.
An adopter whose own package is a client wrapper can use the existing `own_packages`-derived `<Name> <package part>` rule.
A flagged, unmasked project name that is also named by an own package includes the same brief guidance as a configuration hint.
