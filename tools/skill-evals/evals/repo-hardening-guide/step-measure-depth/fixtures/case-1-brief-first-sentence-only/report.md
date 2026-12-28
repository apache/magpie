<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Session: profile `self-admin`, saved depth `brief`, `known_terms` empty, no term explained yet.
The next measure is `H-WF-02`, level `essential`, result GAP.

Contents of `H-WF-02.md`, with its category page `learn/categories/WF.md` available:

```markdown
# H-WF-02 · Restrict workflow token permissions

Workflows get read-only `GITHUB_TOKEN` permissions unless a job needs more.

## Why it matters

**What it is.** Each workflow sets `permissions:` to the least it needs, at the top and per job.

**What it protects.** The repository from a compromised step that uses the token to push code or edit releases.

**If you skip it.** On repositories created before 2023 the default token can write to almost everything, so one compromised action can push to your branches. Every workflow you add inherits the same exposure until the default is changed.

**Before you turn it on.** A workflow that pushes or comments needs the write permission named on its job, or it fails with a 403.
```
