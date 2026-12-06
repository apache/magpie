<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Skill name: publication-text-scrub
Purpose: Prevent an unredacted private reference from appearing in outgoing commit or pull-request text.

Workflow:
- Before push, explicitly grep the outgoing commit and pull-request text for the private-reference pattern.
- A deterministic scrub can flag the same pattern before the push step.
- Keep the skill's explicit grep step as the fallback on harnesses without the mod.
