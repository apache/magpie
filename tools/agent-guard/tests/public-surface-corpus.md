<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Public-surface scrub corpus](#public-surface-scrub-corpus)
  - [File format](#file-format)
  - [Case fields](#case-fields)
  - [Adding a case](#adding-a-case)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Public-surface scrub corpus

[`public-surface-corpus.json`](public-surface-corpus.json) lists commands with the decision the public-surface scrub must reach for each.
The cases are plain data, so any implementation of the scrub can run them, whatever harness it runs in.
[`test_public_surface_corpus.py`](test_public_surface_corpus.py) runs every case through agent-guard's `dispatch()`
and the [`public-surface` guard](../../../plugins/magpie-security/skills/issue-fix/guards/public_surface.py):
the guard reads the case's `files` instead of the disk, the `git` and `gh` lookups answer from its `lookups`,
and the environment is its `env`.

## File format

The corpus is a strict JSON array: double quotes, no comments, no trailing commas, no repeated keys,
written as Python's `json.dumps(cases, indent=2, ensure_ascii=False)` with a final newline,
so a change to one case is a change to its own lines.
It carries no license header, which strict JSON cannot hold; `.rat-excludes` names it.
[`tools/dev/tests/test_public_surface_corpus.py`](../../dev/tests/test_public_surface_corpus.py) checks the layout and the fields below.

## Case fields

| Field | Required | Meaning |
|---|---|---|
| `name` | yes | A unique name: what the case checks, or the test it came from, with `[n]` when one test gave several cases, or `[n: label]` with what sets the case apart, usually the label that test printed. |
| `command` | yes | The Bash command line, as the agent would run it. |
| `cwd` | no | The absolute directory the command starts in. Absent, it starts in the session directory, as a harness that tracks the shell's directory reports it. |
| `env` | no | Environment variables the session inherited, name to value. |
| `files` | no | Path to content for every file the case's filesystem holds. A path not listed does not exist; a path whose content is `null` exists but cannot be read, like a FIFO, a device or a larger file. |
| `lookups` | no | Lookup key to standard output, for the `git` and `gh` commands that confirm an exemption. |
| `expect.blocked` | yes | Whether the scrub blocks the command. |
| `expect.terms` | no | Labels that must be among the matched terms; others may match too. |
| `expect.exactTerms` | no | The matched terms are exactly these labels, each listed once, in any order; an empty list means none. Not with `terms`. |

`files` holds the files the scrub reads for the case.
`lookups` holds every answer the test the case came from made available,
not only what today's implementation asks.
A case named for an exemption it prevents also has the lookup answers that would grant that exemption if a check were missing,
even where its test did not supply them,
so a regression that skips that check changes the case's decision.

A `files` path lies under `cwd` (or a directory the command moves to) for a checkout's `.git/config` or project manifest,
or is relative, such as `.apache-magpie-local/project.md`, for a file in the session directory.
The scrub reads the manifests in the session directory as well as in the directories the line moves to.
A relative manifest is read whatever directory the line moves to,
so it is where a case puts a project configuration that applies to every command on the line.
The agent can write every such file, so its values may only widen the scan.
A file the command names (`-F`, `--body-file`, `--input`, `body=@<path>`) is listed
resolved against the directory the command runs in,
or as written when that directory is unknown.
A worktree's `.git` file points to its git directory,
which may lie outside `cwd`.
No path starts with `~`: the scrub reads a user file under the `HOME` given in `env`.

A `gh` lookup's key is the command's argument vector joined with single spaces,
for example `gh api repos/org/proj-s --jq .visibility`
or `gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]`.
A `git` lookup runs in a directory, the one the command it confirms runs in,
so its key adds ` @ ` and that absolute directory,
for example `git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/proj-s`.
When the case has no `cwd` and the line does not move to a directory,
the lookup runs in the session directory and the key ends in `@ (session directory)`.
A lookup whose key is missing exits non-zero,
which is also how a lookup that fails or runs out of time counts: no exemption.

The term labels are the names of `DEFAULT_TERMS` in
[`magpie_vcs.publication`](../../vcs/src/magpie_vcs/publication.py)
and the scrub's own labels, such as `dynamic input` and `wrapped command`.
A case that expects a block passes only on the scrub's own refusal or the engine's,
never on the guard's `could not check this command` error.

## Adding a case

Add a command-to-decision check here rather than to a test of its own,
and keep [`test_skill_guards.py`](test_skill_guards.py) for what a case cannot express,
such as the reason text, the lookups asked, or the lookup budget.
Give the case the files the scrub reads and every lookup answer the situation implies,
including the answers that would exempt the command if a check were missing.
