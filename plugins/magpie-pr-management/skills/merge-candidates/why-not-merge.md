<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Why the skill does not merge (Agentic Autonomous)

[Agentic Autonomous](../../../../docs/modes.md#agentic-autonomous) is off.
This skill operates in **Agentic Triage** (`capability:triage`). It finds
and classifies candidates and proposes them to a maintainer. When `enable_approve`
is `true` (the default), the skill can submit an [`APPROVE` review](actions/approve.md)
only after the maintainer confirms that individual PR by index.
The maintainer performs the merge.

Even when Agentic Autonomous is enabled, a maintainer must confirm every
merge. [RFC-AI-0004, Principle 1](../../../../docs/rfcs/RFC-AI-0004.md#agentic-autonomous-autonomous-analysis-confirmed-merges)
allows one confirmation for similar changes reviewed together, provided
each change is listed and the maintainer can remove any of them.

A merge action would require a **separate `mode:Autonomous` change** with
its own safety protocol, including a live check of the gates immediately
before merge, a head-SHA optimistic lock, respect for branch protection
(no `--admin`, no force), and a record of who confirmed each merge in the
session history.
