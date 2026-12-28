<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Session: profile `self-admin`, saved depth `targeted`, `known_terms` is `["sha-pinning"]`, no term explained yet in this conversation.
The next measure is `H-WF-05`, level `essential`, result GAP.

Contents of `H-WF-05.md`:

```markdown
# H-WF-05 · Pin actions and keep tokens narrow

Third-party actions are pinned to a commit and run with a narrow token.

## Why it matters

**What it is.** Every `uses:` line names a full commit hash (SHA pinning), and each workflow sets its `GITHUB_TOKEN` permissions to the minimum.

**What it protects.** Your secrets and branches from an action whose tag was moved to malicious code.

**If you skip it.** A moved tag runs attacker code on your next build, with a token that may be able to write.

**Before you turn it on.** The update bot needs a `github-actions` entry so the pinned hashes keep being updated.
```
