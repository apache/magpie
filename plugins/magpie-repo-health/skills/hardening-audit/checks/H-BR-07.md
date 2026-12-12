<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-07 · Keep release tags fixed

Once published, a release tag should keep pointing to the same commit.

- **GitHub API** Check active rulesets with target `tag` against actual release names, including prereleases.
  Verify both `update` and `deletion` restrictions and inspect their exceptions.

**Pitfall** Blocking updates alone still allows a tag to be deleted and recreated.

## Change routes

- `self-admin` Propose an API tag ruleset with both restrictions.
- `delegated` Draft an admin request naming the tag patterns and both restrictions.
- `asf` Propose a tag ruleset in `.asf.yaml` instead of the obsolete `protected_tags` key.
