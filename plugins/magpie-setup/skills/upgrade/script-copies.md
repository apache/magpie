<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# User-scope script copies

Read when a user-scope script copy differs from its framework source.

## Gather: the source a copy is installed from

The source is the one [`script-inventory.md` → Where a copy is installed from](../isolated-setup-update/script-inventory.md#where-a-copy-is-installed-from) names, and nothing else.

- **Marketplace install** (`~/.claude/magpie/security-tools/` exists): the plugin's copy, `~/.claude/magpie/security-tools/agent-isolation/<file>` (the packages under `container-gateway/` and `skill-evals/` beside it).
  Compare the user-scope copy with it and record its SHA-256.
- **Framework checkout** (no plugin link): not a plan item.
  Never run the checkout's own `tools/agent-isolation/verified-copy.sh`: it is code the agent can edit, so it cannot vouch for the checkout.
  *Run these yourself* gives its command for the user's own terminal (`tools/agent-isolation/verified-copy.sh <checkout> <path> <copy>`, one per source)
  and, in the same entry, names installing the `magpie-security-tools` plugin as the way to let the agent refresh it next time: the agent may run the plugin's shipped copy of the helper.
- **Neither** (a snapshot install with no plugin link): not a plan item; *Run these yourself* gives the `git clone` and `verified-copy.sh` commands.

Never take the source from `<framework>` under `~/.cache/apache-magpie/framework/` or from an `.apache-magpie/` snapshot.

## Gather: stale copy or local edits

A user-scope script copy that differs from its framework source may be an older shipped version or may carry the user's own edits.
First look the copy's SHA-256 (`shasum -a 256 <copy>`) up in `shipped-hashes.json`, under the copy's framework source:
`tools/agent-isolation/shipped-hashes.json` in a framework checkout, or `~/.claude/magpie/security-tools/agent-isolation/shipped-hashes.json` where the `magpie-security-tools` plugin is installed.
A listed hash means the copy is the version of the releases listed beside it: an older shipped version, stale.
An unlisted hash does not by itself mean local edits, since the manifest lists released versions only, not the commits between them: go on to the history check.
Where the framework's full git history is readable inside the sandbox (a framework checkout for which `git rev-parse --is-shallow-repository` prints `false`), look up the copy's blob hash (`git hash-object`) in `git log --raw --no-abbrev --format= -- <source>`.
A match means the copy is an older shipped version: it is stale.
No match means local edits.
With no manifest match and no history to look in, or only part of it (a marketplace or snapshot install, or a shallow clone), the two cannot be told apart: record the lines only the installed copy has, for the plan to show.

## Plan: script copies

**Script copies.** Only a copy listed under *Plain content diffs* in [`script-inventory.md`](../isolated-setup-update/script-inventory.md), whose source Gather found or verified, can be a plan item.
The item names its source and the SHA-256 recorded at Gather, and installs a script with `install -m 0755 <source> <copy>`: the plugin's files are mode `0644`, so a plain `cp` would leave a script that is not executable.
Anything else goes under *Run these yourself* as a re-run of the [`setup-isolated-setup-install`](../isolated-setup-install/SKILL.md) step that installs it:
the `gpg-touch-wrap-*` symlinks and `shims/` are Step K, a `~/.claude/git-hooks/` flavour is Step P.3, the `container_gateway` package is Step L, the `skill_evals` package with `magpie-run-evals.sh` is Step M, and `agent-guard.py` with `guards.d` is the agent-guard wiring of Step P.
A copy Gather found to be an older shipped version is stale: *Update*, or *Fix* when the framework copy carries a security fix.
A copy with local edits goes under *Still open* with its diff path.
A copy that could not be told apart (no history to compare, or only a shallow clone's) is an *Update* or *Fix* item whose line ends `(replaces N lines only this copy has)`.
Its `details <n>` lists those lines, and its bypassed call saves the old copy to the scratch directory before writing.
This deliberately relaxes `setup-isolated-setup-update`'s "never re-`cp`" for plain-content copies only, under the checksum rule.

## Apply: local edits are never a plain overwrite

3. **Local edits are never a plain overwrite.**
   A user-scope script copy with local edits is skipped with its diff written to the scratch directory; *Still open* names the diff path.
   Gather should already have kept such a copy out of the plan; this is the last guard.
   An item marked `(replaces N lines only this copy has)` saves the old copy to the scratch directory in the same bypassed call, before writing, and *Done* names that path.
   The write takes the source and mode the item names (`install -m 0755`), never `<framework>` under `~/.cache/apache-magpie/framework/`.
   Only a plain-content script copy is ever copied; every other script entry is already under *Run these yourself*.
