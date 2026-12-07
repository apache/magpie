<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Skill name: dependency-sweep
Purpose: Review a fixed queue of dependency updates.

Workflow:
- Analyze each update using the portable skill steps.
- After every item, spend a model turn re-rendering a progress table with completed, remaining, and failed counts.
- Keep all analysis and decisions in the skill; the progress table is presentational only.

Without a mod, the skill continues to print the progress table in Markdown.
