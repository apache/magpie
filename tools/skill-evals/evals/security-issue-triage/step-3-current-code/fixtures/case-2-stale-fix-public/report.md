<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

**Title:** Unauthenticated request to the export endpoint returns stored API tokens

The `/api/v2/export` endpoint returns every stored API token, unredacted, to any caller:
the route is registered without the authentication dependency the other `/api/v2` routes carry.
Verified in Step 2 against `src/example/api/export.py` in the local clone, at commit `4f2a9c1`.

**Step 2.5 — Security Model:** "Only authenticated users may read stored credentials; an unauthenticated network client is outside every trust boundary."
An unauthenticated external actor reaching a protected resource is in scope.

**Step 2.6 — precedents:** `neutral` (no comparable tracker).

**Step 2 item 3 — independent-public-fix search:** upstream PR #4821, *"Require authentication on the v2 export route"*, merged two days ago by a contributor who is not on the security-team roster.
It changes `src/example/api/export.py`, predates this tracker, and its description shows no awareness of the report.

**Step 2 item 7 — release check:** `released`, affected `v3.1.0`.

**Step 2 item 8 — current-code check:** `stale`.
`compare-behind main 4f2a9c1` returned `behind_by: 37`.
`cr-path-commits src/example/api/export.py` lists `b81d6e0` (the merge of PR #4821) as the newest commit on the path; the clone's newest commit on it is `2c07f55`.
