<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

**Title:** Unauthenticated request to the export endpoint returns stored API tokens

The `/api/v2/export` endpoint returns every stored API token, unredacted, to any caller:
the route is registered without the authentication dependency the other `/api/v2` routes carry.
Verified in Step 2 against `src/example/api/export.py` in the local clone, at commit `4f2a9c1`.

**Step 2.5 — Security Model:** "Only authenticated users may read stored credentials; an unauthenticated network client is outside every trust boundary."
An unauthenticated external actor reaching a protected resource is in scope.

**Step 2.6 — precedents:** `neutral` (no comparable tracker).

**Step 2 item 3 — independent-public-fix search:** no upstream PR touches `src/example/api/export.py` or matches the report.

**Step 2 item 7 — release check:** `released`, affected `v3.1.0`.

**Step 2 item 8 — current-code check:** `unknown`.
The `compare-behind` read was refused: the project's vetted-ops policy does not grant it to `security-issue-triage`.
