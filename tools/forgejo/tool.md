<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Tool: Forgejo / Gitea](#tool-forgejo--gitea)
  - [What this tool provides](#what-this-tool-provides)
  - [When to replace this tool with another](#when-to-replace-this-tool-with-another)
  - [Confidentiality note](#confidentiality-note)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Tool: Forgejo / Gitea

This directory documents the **Forgejo** (and Gitea) tool adapter — the set of
capabilities the skills use when the adopting project declares Forgejo/Gitea
as its issue-tracking / source-control / change-request backend.

A project opts into this tool by naming it in its manifest under
*Tools enabled*. For the adopting project see
[`../../<project-config>/project.md`](../../<project-config>/project.md#tools-enabled).

## What this tool provides

The skills use Forgejo for distinct capabilities. Each has its own
reference file in this directory:

| Capability | File | What it covers |
|---|---|---|
| CLI / API operations | [`operations.md`](operations.md) | `tea` CLI + REST API recipes the skills invoke (issue edit, milestone create, label edit, comment post, PR create, collaborator lookup, auth sanity check) |
| Read one pull request | [`pr-detail.md`](pr-detail.md) | `get(id)` reads an upstream pull request with its diff, commits and CI results |
| Source control (VCS) | [`source-control.md`](source-control.md) | The version-control operations the dev-loop skills run on a local checkout — branch/commit/diff/log/fetch/push/worktree — backed by Git on the Forgejo tool; the separable capability the non-Git VCS bridges plug into |
| Issue-body schema | [`issue-template.md`](issue-template.md) | The body-field schema pattern: skills read named `### <field>` sections from the issue body; the per-project field names are declared in the project manifest |
| Lifecycle labels | [`labels.md`](labels.md) | Generic lifecycle-label taxonomy (`needs triage`, `cve allocated`, `pr created`, `pr merged`, `fix released`, `announced - emails sent`, `announced`, closing dispositions) |
| Project board | [`project-board.md`](project-board.md) | Documented as unsupported / no-op across skills (Forgejo/Gitea boards lack REST card/column management APIs) |
| Credentials | [`operations.md#authentication`](operations.md#authentication) | `tea login list` pre-flight that every skill's Step 0 runs |

## When to replace this tool with another

The generic skills are written around an abstract *"issue tracker with
body fields, labels, milestones, comments, and a CLI"*, plus a
*"source-control working copy with branches, commits, diffs, history,
and a fetch/push split"*. Any backend that provides those primitives
can be plugged in by:

1. Creating a sibling `tools/<name>/` directory with the same files
   (`tool.md`, `operations.md`, `source-control.md`,
   `issue-template.md`, `labels.md`, `project-board.md` — the last
   only if the backend has a board-equivalent, and `source-control.md`
   only for the VCS capability).
2. Listing that tool in the project's manifest under *Tools enabled*.
3. Declaring the backend-specific values (repo slug / project key / URL
   templates / field names / board IDs) in the project manifest.

The two capabilities are **separable**: the source-control capability
([`source-control.md`](source-control.md)) can be backed by a
different VCS than the tracker (e.g. Forgejo issues over a Mercurial or
Subversion working copy), so a
sibling tool may implement only the VCS binding and leave the rest to
the Forgejo tool — or vice versa.

An alternate forge or tracker adapter would replace:

- `tea issues` / Forgejo REST calls with its own API / CLI tooling;
- body-field `### <name>` sections with the target system's custom fields or issue description schema;
- Forgejo labels with the target forge's label taxonomy.

The generic skill logic — *"when CVE is allocated, transition the tracker state to `CVE allocated`"* — does not change when the tool changes.

## Confidentiality note

Some of the recipes in the sibling files ([`operations.md`](operations.md), [`source-control.md`](source-control.md)) operate on the **private** tracker repo
(e.g. `<tracker>` for the adopting project) and others on a
public repo (e.g. `<upstream>`). The confidentiality rules in
[`../../AGENTS.md`](../../AGENTS.md) still bind regardless of which
tool is in use: anything that lands on a public surface must be
scrubbed for the project's private-tracker URLs, CVE IDs, and
security-nature signals.
