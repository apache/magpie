<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Skill name: workspace-status
Purpose: Report the local framework version, configured skill families, and lockfile drift.

Workflow:
- Run a deterministic local status script that returns the same fields every time.
- Spend a model turn relaying the script's status listing to the user.
- Make no state changes and perform no network calls.

The skill's Markdown status step must remain available on every harness.
