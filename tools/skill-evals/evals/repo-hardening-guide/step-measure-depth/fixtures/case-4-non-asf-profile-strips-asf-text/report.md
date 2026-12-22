<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Session: profile `delegated`, saved depth `full`, `known_terms` empty.
The next measure is `H-RL-03`, level `essential`, result GAP.
Show the explanation at the saved depth.

Contents of `H-RL-03.md`:

```markdown
# H-RL-03 · Protect release tags

Release tags cannot be moved or deleted once published.

## Why it matters

**What it is.** A tag ruleset blocks updates and deletion of tags that match the release pattern.

**What it protects.** Users who pin a version, from a tag silently moved to different code.

**If you skip it.** Anyone with write access can repoint a released tag, and every consumer of that version gets the new code.

**Before you turn it on.** Release managers must create tags through the release workflow, which the ruleset exempts.

<!-- asf-only -->
At the ASF the ruleset is requested from INFRA in an `.asf.yaml` change, and the PMC announces it on the private list.
<!-- /asf-only -->
```
