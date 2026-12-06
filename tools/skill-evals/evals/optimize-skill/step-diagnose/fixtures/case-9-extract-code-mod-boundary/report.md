<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Target: .claude/skills/release-prepare/SKILL.md

wc -l SKILL.md: 412
Largest section: "## Step 3 — Check readiness" (88 lines) — within range,
no dominating section.

Placeholder linter: clean.
In-context reads: none.
Per-item fetch loop: none — the release records are fetched upfront.
Pre-flight filter: present.
Embedded code: Step 3 contains a 67-line, placeholder-free Python program
that renders a deterministic status/progress table and emits a final `ready`
field from the fetched records. The model runs the program, reads its output,
and uses the result to choose the documented evidence-repair or review step.
Verbose prose: absent — the surrounding orchestration is concise.
Model turns: one turn runs the program and consumes its output before choosing
the next workflow step; the table is not re-rendered or relayed.
