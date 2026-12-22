<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-07 · Keep release tags fixed

Once published, a release tag should keep pointing to the same commit.

## Why it matters

**What it is.** A tag ruleset that stops anyone from moving or deleting a release tag once it exists.

**What it protects.** The link between a version number and the code your users built, reviewed or audited.

**If you skip it.** Whoever can push can point `v1.2.0` at different code, and everyone who builds from that tag afterwards gets it.
That is how the `tj-actions/changed-files` compromise reached its users in March 2025: its existing tags were moved to a malicious commit
([GitHub advisory](https://github.com/advisories/GHSA-mrrh-fwg8-r2c3)).

**Before you turn it on.** A wrong tag can no longer be fixed by moving it; you publish a new version instead.
Release scripts that recreate or force-push a tag, for a re-spun release candidate for example, fail, so give each candidate its own tag name.
Block deletion as well as updates, since a deleted tag can be recreated on another commit; a repository admin sets the ruleset.

## How it is checked

- **GitHub API** Check active rulesets with target `tag` against actual release names, including prereleases.
  Verify both `update` and `deletion` restrictions and inspect their exceptions.

**Pitfall** Blocking updates alone still allows a tag to be deleted and recreated.

## Change routes

- `self-admin` Propose an API tag ruleset with both restrictions.
- `delegated` Draft an admin request naming the tag patterns and both restrictions.
- `asf` Propose a tag ruleset in `.asf.yaml` instead of the obsolete `protected_tags` key.
