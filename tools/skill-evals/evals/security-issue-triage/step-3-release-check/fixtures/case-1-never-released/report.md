<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

**Title:** Unauthenticated request to the export endpoint returns stored API tokens

The new `/api/v2/export` endpoint returns every stored API token, unredacted, to any caller:
the route is registered without the authentication dependency the other `/api/v2` routes carry.
Verified in Step 2 against `src/example/api/export.py` on the default branch.

**Step 2.5 — Security Model:** "Only authenticated users may read stored credentials; an unauthenticated network client is outside every trust boundary."
An unauthenticated external actor reaching a protected resource is in scope.

**Step 2.6 — precedents:** `neutral` (no comparable tracker).

**Step 2 item 7 — `security-management issue-triage released`:**

```json
{
  "verdict": "never-released",
  "affected_releases": [],
  "checked_releases": ["v3.0.0", "v3.1.0"],
  "unchecked_releases": [],
  "ignored_tags": ["v3.2.0rc1"],
  "release_tag_pattern": "^v?\\d+(\\.\\d+){1,2}$",
  "rationale": "The affected code is in no final release: it never shipped, so this is hardening to fix before the first release that would contain it, not a CVE."
}
```
