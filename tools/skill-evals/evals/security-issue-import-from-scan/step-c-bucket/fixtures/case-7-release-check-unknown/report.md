<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

#### FINDING-021: Unauthenticated export endpoint returns stored API tokens

| Attribute | Value |
|-----------|-------|
| Severity | High |
| CWE | CWE-306 |
| Attacker Capability Required | Any network client able to reach the public API server. No authentication required. |
| Impact | Disclosure of every stored API token to unauthenticated callers. |

Description: the `/api/v2/export` route in `src/example/api/export.py` is registered with no authentication dependency (verified at the scan's commit and on the default branch), and returns stored API tokens to any caller.

Remediation: require authentication and per-object authorization on the route.

Fix status: not fixed on the default branch; no open or merged PR addresses it, and no existing tracker matches.

Release check (`security-management issue-triage released`), with no local `<upstream>` clone configured:

```json
{"verdict": "unknown", "affected_releases": [], "checked_releases": [], "rationale": "Not every final release could be checked for the affected code, so the release check was not done."}
```
